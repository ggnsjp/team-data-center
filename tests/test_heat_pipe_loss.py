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


def test_a_trunk_two_data_centers_share_is_counted_once():
    """Data center B reaches its user only through A's trunk (A-j). Each data center can heat one of
    the two hospitals, so both run on the trunk; its loss is made up once, not once per data center."""
    inst = instance([(0, 0), (0, 50)],
                    [("j", "public", (1000, 0), 50.0), ("h1", "hospital", (2000, 0), 3000.0),
                     ("h2", "hospital", (2000, 300), 3000.0)],
                    it=[{"low": 1.0, "high": 1.0}, {"low": 1.0, "high": 1.0}])
    edges = [(0, 1), (0, 2), (2, 3), (2, 4)]                       # A-B, A-j, j-h1, j-h2
    plan = solve(inst, Params(mode="central", loss_model="pipe", **EXACT), SCENS, edges=edges)
    assert {int(plan.assign[1]), int(plan.assign[2])} == {0, 1}    # one hospital per data center
    trunk = plan.E.index((0, 2))
    assert (plan.g[1:, trunk] + plan.g[1:, trunk + len(plan.E)] > 0.5).all()   # both on A-j
    assert np.allclose(plan.loss, plan.loss_net.sum())               # every built link counted once
    assert np.allclose(plan.loss_dc.sum(axis=(0, 1)), plan.loss)
    plan_ok(plan)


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
