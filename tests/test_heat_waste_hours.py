"""Model v3, step C: the waste heat hour by hour (Params.waste_balance='hourly')."""
import numpy as np
import pytest

from dcopt.heat import design
from dcopt.heat.network import (HOURS, Params, _start, build_model, design_hour_draw, evaluate, share_lines, solve,
                                solve_kernel, user_data)

from synthetic import SCENS, instance, scaled_it, small_shared, two_users

EXACT = dict(mip_rel_gap=0.0, time_limit=60)
GRID = np.array(design.SHARE_GRID)


def shares_params(**kw):
    return Params(sizing="hourly", waste_balance="hourly", **{**EXACT, **kw})


def one_hospital(it=1.0, it_high=None):
    """One data center and one hospital 600 m away. A hospital is heated all day, every day."""
    return instance([(0, 0)], [("hosp", "hospital", (600, 0), 5000.0)],
                    it=[{"low": it, "high": it if it_high is None else it_high}])


def it_for(inst, P, part):
    """The IT load (MW) at which the data center gives off `part` of what its users draw at their peaks."""
    ud = user_data(inst, P, SCENS)
    return part * float(ud.rho @ (P.alpha * ud.peak)) / P.recovery


def capped_share(hrs, cls, month, pi):
    """By hand: the part of the month's heat a load of the class still gets when capped at pi x its peak."""
    load = design.class_load(hrs, cls, design.design_temperature(hrs))
    x = load[hrs.month == month] / load.max()
    return float(np.minimum(x, pi).sum() / x.sum())


def test_capped_energy_runs_from_0_to_1_and_bends_down(hours):
    curves = design.capped_energy(tuple(design.CLASSES))
    for cls, rows in curves.items():
        for i, month in enumerate(design.MONTHS):
            row = rows[i]
            if not np.isfinite(row).all():
                continue                                             # the class draws nothing in this month
            assert row[0] == 0.0 and row[-1] == pytest.approx(1.0)
            slopes = np.diff(row) / np.diff(GRID)
            assert (slopes >= -1e-12).all() and (np.diff(slopes) <= 1e-9).all()
            assert row[7] == pytest.approx(capped_share(hours, cls, month, GRID[7]))
    # road heating is on at its design output or off: half the output gives half the heat
    snow = curves["snow"]
    assert np.allclose(snow[np.isfinite(snow).all(axis=1)], GRID[None, :])
    # a load that follows the temperature all day keeps most of its heat at half its peak
    assert 0.6 < curves["hospital"][0][7] < 1.0


def test_classes_that_draw_in_the_same_hour(hours):
    assert design.largest_sets(np.array([[1, 0], [1, 1], [0, 1], [0, 0]])).tolist() == [[1.0, 1.0]]
    dh = design.design_hours(("greenhouse", "school", "hospital"))
    # greenhouses heat at night and schools by day; the hospital draws with either
    assert sorted(map(tuple, dh.on.tolist())) == [(0.0, 1.0, 1.0), (1.0, 0.0, 1.0)]


@pytest.mark.parametrize("mode", ["ambient", "central"])
def test_a_user_gets_the_share_of_its_peak_that_the_waste_heat_covers(hours, mode):
    """The data center gives off half of what the hospital draws at its peak (0.8 of it at the high IT
    load). The hospital gets that share, and in the winter months the heat a load capped there adds up to."""
    P = shares_params(mode=mode)
    low = it_for(one_hospital(), P, 0.5)
    inst = one_hospital(low, 1.6 * low)
    plan = solve(inst, P, SCENS)
    ud = plan.ud
    assert plan.connected == [0]
    peak = P.alpha * ud.peak[0]
    assert np.allclose(plan.allot[0], [0.5 * peak, 0.8 * peak])
    given = plan.W[0, 0, :] / HOURS[0]                               # MW of waste heat in each scenario
    assert np.allclose(design_hour_draw(plan)[0, :, 0], given)       # all of it is drawn in the design hour
    curve = design.capped_energy(("hospital",))["hospital"]
    less = 0
    for w, part in enumerate((0.5, 0.8)):
        for i, month in enumerate(design.MONTHS):
            demand = ud.demand[0, month - 1, w]
            # the month's demand times the curve, and never more than the share drawn all month
            by_hand = min(demand * np.interp(part, GRID, curve[i]), part * peak * HOURS[month - 1])
            assert plan.s[0, 0, month - 1, w] == pytest.approx(by_hand, rel=1e-6)
            less += by_hand < demand - 1e-6
    assert less >= 7                                                  # in most winter months less than the demand


def test_the_lines_lie_on_or_under_the_curve(hours):
    P = shares_params()
    inst = one_hospital()
    ud = user_data(inst, P, SCENS)
    slope, icpt, keep = share_lines(ud, P)
    peak = P.alpha * ud.peak[0]
    month = 1
    for part in (0.03, 0.22, 0.5, 0.77, 1.0):
        lines = slope[0, month - 1, 0] * part * peak + icpt[0, month - 1, 0]
        counted = min(lines[keep[0, month - 1, 0]].min(), ud.cap[0, month - 1, 0])
        true = ud.demand[0, month - 1, 0] * capped_share(hours, "hospital", month, part)
        assert counted <= true + 1e-9
        assert counted >= 0.97 * true
    assert keep[0, month - 1, 0].sum() <= len(GRID) - 1


def test_users_that_draw_at_different_hours_each_get_their_whole_peak(hours):
    """A greenhouse (night) and a school (day) on one data center that gives off just what the larger of
    the two draws at its peak. They never draw together, so both get their whole peak."""
    P = shares_params(mode="central")
    ud = user_data(two_users(), P, SCENS)
    each = ud.rho * P.alpha * ud.peak                                 # MW of waste heat at each user's peak
    plan = solve(two_users(it=1.001 * each.max() / P.recovery), P, SCENS)
    assert plan.connected == [0, 1]
    assert np.allclose(plan.allot, (P.alpha * ud.peak)[:, None])
    given = plan.W[0, 0, :] / HOURS[0]
    assert (given < 0.99 * each.sum()).all()                          # less than the two peaks added up
    assert (design_hour_draw(plan)[0] <= given[:, None] + 1e-9).all()  # each set of classes fits


def test_users_that_draw_in_the_same_hour_share_the_heat(hours):
    """Two hospitals, heated all day, on a data center that gives off 0.6 of what they draw together at
    their peaks: their shares add up to 0.6 of their peaks."""
    def two_hospitals(it=1.0):
        return instance([(0, 0)], [("h1", "hospital", (600, 0), 5000.0), ("h2", "hospital", (-600, 0), 5000.0)],
                        it=[{"low": it, "high": it}])
    P = shares_params(mode="central")
    plan = solve(two_hospitals(it_for(two_hospitals(), P, 0.6)), P, SCENS)
    assert plan.connected == [0, 1]
    peaks = P.alpha * plan.ud.peak
    assert np.allclose(plan.allot.sum(axis=0), 0.6 * peaks.sum())
    assert np.allclose(design_hour_draw(plan)[0, :, 0], plan.W[0, 0, :] / HOURS[0])


def test_firm_peak_connects_a_user_only_if_its_whole_peak_is_covered(hours):
    P = shares_params(mode="central")
    half = it_for(one_hospital(), P, 0.5)
    shared = solve(one_hospital(half), P, SCENS)
    assert shared.connected == [0]
    firm = solve(one_hospital(half), shares_params(mode="central", firm_peak=True), SCENS)
    assert firm.connected == []
    # with the whole peak covered the firm plan is the plan with shares
    enough = one_hospital(2.2 * half)
    a = solve(enough, P, SCENS)
    b = solve(enough, shares_params(mode="central", firm_peak=True), SCENS)
    assert a.connected == b.connected == [0]
    assert b.expected_net == pytest.approx(a.expected_net, rel=1e-9)
    assert np.allclose(b.allot[0], P.alpha * b.ud.peak[0])


@pytest.mark.parametrize("mode", ["ambient", "central"])
def test_with_heat_to_spare_the_hourly_balance_changes_nothing(hours, mode):
    inst = scaled_it(small_shared(), 2.0)                             # 4 to 6 MW of IT load for three small users
    monthly = solve(inst, Params(sizing="hourly", mode=mode, **EXACT), SCENS)
    hourly_ = solve(inst, shares_params(mode=mode), SCENS)
    assert hourly_.connected == monthly.connected
    assert hourly_.expected_net == pytest.approx(monthly.expected_net, rel=1e-9)
    assert np.allclose(hourly_.allot[hourly_.connected], (hourly_.ud.peak[hourly_.connected])[:, None])


@pytest.mark.parametrize("mode", ["ambient", "central"])
def test_a_plan_makes_a_feasible_start_with_shares(hours, mode):
    P = shares_params(mode=mode)
    inst = one_hospital(it_for(one_hospital(), P, 0.5))
    plan = solve(inst, P, SCENS)
    m = build_model(inst, P, SCENS)
    v = _start(m, plan, "expected", None, P)
    rows = m.A @ v
    assert (rows >= m.lo - 1e-6).all() and (rows <= m.hi + 1e-6).all()
    assert (v >= m.lb - 1e-9).all() and (v <= m.ub + 1e-9).all()
    prob = np.array([s.prob for s in SCENS])
    assert float((prob @ m.cost) @ v) == pytest.approx(-plan.expected_net, rel=1e-9, abs=1e-3)


def test_kernel_search_and_evaluation_with_shares(hours):
    P = shares_params(mode="central")
    inst = two_users()                                                # 3 MW of IT load: not the school's whole peak
    plan = solve_kernel(inst, P, SCENS, full_time=20.0)
    assert plan.connected == [0, 1]
    assert (plan.allot[1] < 0.9 * plan.ud.peak[1]).all()
    again = evaluate(plan)
    assert again.expected_net == pytest.approx(plan.expected_net, rel=1e-6, abs=1.0)
    assert np.allclose(again.allot, plan.allot, atol=1e-6)
    # with losses per pipe as well (steps A, B and C together)
    all_three = solve(inst, shares_params(mode="central", loss_model="pipe"), SCENS)
    assert (design_hour_draw(all_three) <= (all_three.W[:, 0, :] / HOURS[0])[:, :, None] + 1e-6).all()


def test_the_hourly_balance_needs_hourly_sizing():
    with pytest.raises(ValueError, match="needs sizing='hourly'"):
        solve(one_hospital(), Params(waste_balance="hourly"), SCENS)
    with pytest.raises(ValueError, match="waste_balance must be"):
        solve(one_hospital(), Params(sizing="hourly", waste_balance="daily"), SCENS)
