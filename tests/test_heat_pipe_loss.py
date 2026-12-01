"""Model v3, step A: heat loss charged per built pipe (Params.loss_model='pipe') instead of a flat share."""
import numpy as np
import pytest

import dcopt.heat.network as net
from dcopt.heat import loss
from dcopt.heat.network import Params, evaluate, solve, solve_kernel

from synthetic import SCENS, instance, tiny

EXACT = dict(mip_rel_gap=0.0, time_limit=60)


def one_user(kind="hospital", it=None):
    """One data center and one large user 600 m away (780 m of route)."""
    return instance([(0, 0)], [("u", kind, (600, 0), 5000.0)], it=it or [{"low": 2.0, "high": 3.0}])


def plan_ok(plan, tol=1e-6):
    """Waste heat (deliveries plus the losses charged) within each data center's limit."""
    assert np.all(plan.waste_used() <= plan.W + tol)


@pytest.mark.parametrize("mode", ["ambient", "central"])
def test_no_loss_in_pipe_mode_is_the_flat_model_with_no_loss(mode, monkeypatch):
    """With every pipe loss set to zero the v3 model is the v2 model with a zero loss share."""
    inst = tiny()
    flat = solve(inst, Params(mode=mode, loss_override=0.0, **EXACT), SCENS)
    monkeypatch.setattr(net, "pipe_loss_mwh", lambda P, length: np.zeros((len(length), len(P.sizes), net.T)))
    pipe = solve(inst, Params(mode=mode, loss_model="pipe", loss_override=0.0, **EXACT), SCENS)
    assert pipe.expected_net == pytest.approx(flat.expected_net, rel=1e-9, abs=1.0)
    assert pipe.connected == flat.connected
    assert float(pipe.loss.max()) == 0.0


def test_one_link_by_hand():
    """Central 60/30 C network, one built link: the loss is U x (45 C - ground) x metres x hours, and
    its cost is the central heat pump's electricity, loss / COP x 25 yen/kWh."""
    inst = one_user()
    P = Params(mode="central", loss_model="pipe", **EXACT)
    plan = solve(inst, P, SCENS)
    assert plan.connected == [0]
    (a, b, metres, k), = plan.built
    dn = P.sizes[k].dn
    by_hand = loss.monthly_loss_mwh([(dn, metres / 1000)], 60.0, 30.0, "pair", 2, 1.2)
    assert np.allclose(plan.loss_net, by_hand, rtol=1e-12)
    assert np.allclose(plan.loss, sum(by_hand))                       # the data center runs in both scenarios
    cop = P.carnot_cop(60.0, 25.0)
    assert plan.loss_cost == pytest.approx(plan.loss / cop * 25_000.0)
    # the same build with no loss at all is worth exactly the loss's cost more
    free = solve(inst, Params(mode="central", loss_override=0.0, **EXACT), SCENS, edges=plan.E, fix=plan.build())
    assert free.expected_net - plan.expected_net == pytest.approx(float(plan.p @ plan.loss_cost), rel=1e-6)
    plan_ok(plan)


def test_ambient_losses_take_waste_heat_not_electricity():
    inst = one_user("greenhouse")
    P = Params(mode="ambient", loss_model="pipe", **EXACT)
    plan = solve(inst, P, SCENS)
    assert plan.connected == [0]
    assert np.all(plan.loss > 0)
    assert np.all(plan.loss_cost == 0)
    # the data center makes up at least the loss of the pipes kept warm, from its waste heat
    assert np.all(plan.loss_dc.sum(axis=0).T >= plan.loss_wt - 1e-6)
    users = np.einsum("udtw,u->dtw", plan.s, plan.ud.r)
    assert np.allclose(plan.waste_used() - users, plan.loss_dc)
    plan_ok(plan)


def test_a_data_center_that_does_not_run_is_charged_no_loss():
    """Data center B has no IT load in the 'low' scenario: its network is not kept warm there, so no
    loss is charged to it and the model stays feasible."""
    inst = instance([(0, 0), (6000, 0)],
                    [("hosp", "hospital", (600, 0), 5000.0), ("pool", "pool", (6500, 0), 5000.0)],
                    it=[{"low": 2.0, "high": 3.0}, {"low": 0.0, "high": 2.0}])
    plan = solve(inst, Params(mode="central", loss_model="pipe", **EXACT), SCENS)
    assert sorted(plan.connected) == [0, 1]
    assert list(plan.assign) == [0, 1]
    assert not plan.runs[1, 0] and plan.runs[1, 1]
    assert plan.loss_dc[1, :, 0].sum() == 0.0
    lo, hi = plan.loss
    assert hi == pytest.approx(plan.loss_net.sum())                # both networks kept warm
    assert hi > lo > 0
    assert np.allclose(plan.loss_dc.sum(axis=(0, 1)), plan.loss)    # made up once, nothing more (it costs)
    plan_ok(plan)


def shared_trunk():
    """Data center B reaches its user only through A's trunk (A-j). Each data center can heat one of
    the two hospitals, so both run on the trunk."""
    inst = instance([(0, 0), (0, 50)],
                    [("j", "public", (1000, 0), 50.0), ("h1", "hospital", (2000, 0), 3000.0),
                     ("h2", "hospital", (2000, 300), 3000.0)],
                    it=[{"low": 1.0, "high": 1.0}, {"low": 1.0, "high": 1.0}])
    return inst, [(0, 1), (0, 2), (2, 3), (2, 4)]                  # A-B, A-j, j-h1, j-h2


def test_a_trunk_two_data_centers_share_is_counted_once():
    """The loss of the trunk that both data centers use is made up once, not once per data center."""
    inst, edges = shared_trunk()
    plan = solve(inst, Params(mode="central", loss_model="pipe", **EXACT), SCENS, edges=edges)
    assert {int(plan.assign[1]), int(plan.assign[2])} == {0, 1}    # one hospital per data center
    trunk = plan.E.index((0, 2))
    assert (plan.g[1:, trunk] + plan.g[1:, trunk + len(plan.E)] > 0.5).all()   # both on A-j
    assert np.allclose(plan.loss, plan.loss_net.sum())               # every built link counted once
    assert np.allclose(plan.loss_dc.sum(axis=(0, 1)), plan.loss)
    plan_ok(plan)


def two_networks(kind_a="pool", mwh_a=3000.0, it_a=0.2, mwh_b=5000.0, apart=6000):
    """Two data centers `apart` metres from each other, each with one user 600 m from it, and only the
    links from each data center to its own user: two networks that do not touch. A has little waste
    heat, B plenty."""
    inst = instance([(0, 0), (apart, 0)], [("ua", kind_a, (0, 600), mwh_a), ("ub", "hospital", (apart, 600), mwh_b)],
                    it=[{"low": it_a, "high": it_a}, {"low": 3.0, "high": 3.0}])
    return inst, [(0, 2), (1, 3)]


def link_loss(plan, e):
    """T: the MWh a month the built link e of the plan loses."""
    k = int(np.argmax(plan.y[e]))
    return net.pipe_loss_mwh(plan.P, [plan.inst.dist[plan.E[e]]])[0, k]


@pytest.mark.parametrize("mode,kind_a,mwh_b", [("central", "pool", 5000.0), ("ambient", "aquaculture", 5000.0),
                                               ("central", "pool", 500.0)])
def test_a_data_center_makes_up_losses_only_on_its_own_network(mode, kind_a, mwh_b):
    """A uses all its waste heat in every month and B has plenty, so the plan would be worth more if B
    made up the loss of A's pipe. No built pipe joins the two networks: A makes its loss up itself.
    (In the third case B's user is small enough for A's pipe, so a share of its heat could be sent over
    that pipe and straight back; that must not put the pipe into B's network.)"""
    inst, edges = two_networks(kind_a, mwh_b=mwh_b)
    plan = solve(inst, Params(mode=mode, loss_model="pipe", **EXACT), SCENS, edges=edges)
    assert list(plan.assign) == [0, 1]
    assert np.allclose(plan.waste_used()[0], plan.W[0])               # A is short of heat all year
    assert np.allclose(plan.loss_dc[0], link_loss(plan, 0)[:, None])  # T x W: the loss of A's own link
    if mode == "central":                                             # (in the ambient loop B may spill more)
        assert np.allclose(plan.loss_dc[1], link_loss(plan, 1)[:, None])
    assert np.all(plan.loss_dc[1] >= link_loss(plan, 1)[:, None] - 1e-6)
    plan_ok(plan)


def test_a_data_center_without_users_makes_up_no_loss():
    inst, edges = two_networks("hospital", 5000.0, 0.3)               # A's user is not worth connecting
    plan = solve(inst, Params(mode="central", loss_model="pipe", **EXACT), SCENS, edges=edges)
    assert list(plan.assign) == [-1, 1]
    assert plan.loss_dc[0].sum() == 0.0
    assert np.allclose(plan.loss_dc[1], link_loss(plan, 1)[:, None])
    # ... and none when a built link joins it to the network: B then serves both users through A
    inst, edges = two_networks(apart=500)
    plan = solve(inst, Params(mode="central", loss_model="pipe", **EXACT), SCENS, edges=[(0, 1)] + edges,
                 force_edges=True)
    assert list(plan.assign) == [1, 1]
    assert plan.loss_vars["u"][:, 0].sum() == 0 and plan.loss_dc[0].sum() == 0.0
    assert np.allclose(plan.loss, plan.loss_net.sum())                # all three links are kept warm, by B


def test_data_centers_joined_by_a_built_link_share_the_losses():
    """The same two data centers 500 m apart, each kept on its own user. With a built link between them
    B can take A's pipe into its network and make its loss up, and A delivers that much more heat."""
    inst, edges = two_networks("aquaculture", apart=500)
    P = Params(mode="ambient", loss_model="pipe", **EXACT)
    apart = solve(inst, P, SCENS, edges=edges)
    assert list(apart.assign) == [0, 1]
    joined_edges = [(0, 1)] + edges
    y = np.zeros((3, len(P.sizes)))
    y[0, 0], y[1:] = 1.0, apart.y                                     # a DN50 link from A to B
    joined = solve(inst, P, SCENS, edges=joined_edges, fix={"y": y, "x": apart.x, "assign": apart.assign})
    lost = link_loss(apart, 0)                                        # T: the loss of A's pipe
    assert np.allclose(apart.loss_dc[0], lost[:, None])               # apart: A makes it up
    assert np.allclose(joined.loss_dc[0], 0.0)                        # joined: B does
    assert joined.loss_vars["u"][:, 1].tolist() == [1.0, 1.0, 1.0]    # the link between them is in B's network too
    more = np.einsum("udtw,u->tw", joined.s - apart.s, joined.ud.r)
    assert np.allclose(more, lost[:, None])                           # A's waste heat goes to its user instead
    plan_ok(joined)


def test_network_reach_feeds_every_node_from_the_data_center():
    E = [(0, 2), (2, 3), (3, 4), (1, 5)]
    links = np.array([[True, False], [True, False], [False, False], [False, True]])   # nE x D
    phi, reach = net.network_reach(E, 6, links)
    assert reach.tolist() == [[1, 0, 1, 1, 0, 0], [0, 1, 0, 0, 0, 1]]
    assert phi[0].tolist() == [2, 1, 0, 0, 0, 0, 0, 0]                # two units leave the data center, one goes on
    assert phi[1].tolist() == [0, 0, 0, 1, 0, 0, 0, 0]
    # a link that does not hang together with its data center stays unreached
    _, reach = net.network_reach(E, 6, np.array([[False, False], [True, False], [False, False], [False, False]]))
    assert reach[0].tolist() == [1, 0, 0, 0, 0, 0]


@pytest.mark.parametrize("case", ["two networks, central", "two networks, ambient", "shared trunk"])
def test_a_plan_makes_a_feasible_start_in_pipe_mode(case):
    """The start vector made from a plan, with its networks, its split of the losses and the flows that
    reach each network, meets every row and bound of the model, and the objective at it is minus the
    plan's net benefit."""
    mode = "ambient" if "ambient" in case else "central"
    inst, edges = shared_trunk() if case == "shared trunk" else two_networks("aquaculture" if mode == "ambient" else "pool")
    P = Params(mode=mode, loss_model="pipe", **EXACT)
    plan = solve(inst, P, SCENS, edges=edges)
    assert len(set(plan.assign[plan.assign >= 0])) == 2               # both data centers serve users
    m = net.build_model(inst, P, SCENS, edges=edges)
    v = net._start(m, plan, "expected", None, P)
    rows = m.A @ v
    assert (rows >= m.lo - 1e-6).all() and (rows <= m.hi + 1e-6).all()
    assert (v >= m.lb - 1e-9).all() and (v <= m.ub + 1e-9).all()
    prob = np.array([s.prob for s in SCENS])
    assert float((prob @ m.cost) @ v) == pytest.approx(-plan.expected_net, rel=1e-9, abs=1e-3)


def test_kernel_search_and_evaluation_run_in_pipe_mode():
    inst = tiny()
    P = Params(mode="central", loss_model="pipe", **EXACT)
    plan = solve_kernel(inst, P, SCENS, full_time=20.0)              # the full MILP starts from the kernel plan
    assert plan.connected
    plan_ok(plan)
    again = evaluate(plan)
    assert again.expected_net == pytest.approx(plan.expected_net, rel=1e-6, abs=1.0)
    assert np.allclose(again.loss, plan.loss)


def test_pipe_mode_with_decided_connections():
    inst = tiny()
    P = Params(mode="ambient", loss_model="pipe", formulation="extended", user_connection="decided", **EXACT)
    plan = solve(inst, P, SCENS)
    assert plan.connected
    assert all(plan.conn[u] >= 0 for u in plan.connected)
    plan_ok(plan)
