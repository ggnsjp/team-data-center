"""Model v3, step B: pipes and the central heat pump sized on design hours (Params.sizing='hourly')."""
from calendar import monthrange

import numpy as np
import pytest

from dcopt.heat import design, hourly
from dcopt.heat.network import (PEAK_FACTOR, Params, _start, build_model, evaluate, link_design_loads, smallest_size,
                                solve, solve_kernel, user_data)

from synthetic import SCENS, instance, small_shared

EXACT = dict(mip_rel_gap=0.0, time_limit=60)


def synthetic_hours(years=(2001, 2002)) -> hourly.Hours:
    """Two made-up winters: a daily temperature wave (coldest at 02:00), a three-day cold spell in
    January and snow on every fifth day from 12:00 to 18:00."""
    rows = [(y, m, d, h) for y in range(years[0], years[1] + 1) for m in hourly.MONTHS
            for d in range(1, monthrange(y, m)[1] + 1) for h in range(1, 25)]
    a = np.array(rows)
    clock = a[:, 3] % 24
    base = {1: -4.0, 2: -3.5, 3: 0.0, 11: 4.0, 12: -1.0}
    t = np.array([base[m] for m in a[:, 1]]) + 4.0 * np.cos(2 * np.pi * (clock - 14) / 24)
    t = t - 8.0 * ((a[:, 1] == 1) & (a[:, 2] >= 10) & (a[:, 2] <= 12))
    snow = 2.0 * ((a[:, 2] % 5 == 0) & (clock >= 12) & (clock <= 18))
    return hourly.Hours(a[:, 0], a[:, 1], a[:, 2], a[:, 3], t, snow / 2, snow > 0, snow,
                        np.full(len(a), 3.0), np.zeros(len(a)), 0)


@pytest.fixture
def hours(monkeypatch):
    hrs = synthetic_hours()
    monkeypatch.setattr(design, "load_hours", lambda years=None: hrs)
    design.design_hours.cache_clear()
    yield hrs
    design.design_hours.cache_clear()


def hourly_params(**kw):
    return Params(sizing="hourly", **{**EXACT, **kw})


def two_users(it=3.0, gh=3000.0, school=1500.0):
    """A data center, a greenhouse 500 m away and a school 200 m beyond it: the first link carries both
    users' heat. The greenhouse heats from 17:00 to 07:00, the school from 08:00 to 16:00."""
    return instance([(0, 0)], [("gh", "greenhouse", (500, 0), gh), ("school", "school", (700, 0), school)],
                    it=[{"low": it, "high": it}])


# --------------------------------------------------------------------------------------------- data
def test_parser_finds_columns_by_header_and_keeps_jma_marks():
    """A made-up page in JMA's layout, columns in a different order: '--' stays none, a precipitation
    of 0.0 is a trace, '×' and blanks are missing, quality marks are dropped."""
    head = ('<tr class="mtx"><th rowspan="2">時</th><th colspan="2">雪(cm)</th><th rowspan="2">気温<br />(℃)</th>'
            '<th colspan="2">風向・風速(m/s)</th><th rowspan="2">降水量<br />(mm)</th>'
            '<th rowspan="2">全天<br />日射量<br />(MJ/㎡)</th></tr>'
            '<tr class="mtx"><th>降雪</th><th>積雪</th><th>風速</th><th>風向</th></tr>')
    cells = {1: ("2", "40", "-3.5", "4.0", "北", "1.5", ""), 2: ("--", "40", "-4.0 )", "×", "北", "0.0", ""),
             3: ("--", "40", "×", "2.0", "北", "--", "0.12")}
    body = "".join(f'<tr class="mtx"><td>{h}</td>' + "".join(f"<td>{c}</td>" for c in cells.get(h, cells[3])) + "</tr>"
                   for h in range(1, 25))
    d = hourly.parse_day(head + body)
    assert d["snow_cm"][:3] == ["2", "--", "--"]
    assert d["t_c"][:3] == ["-3.5", "-4", ""]
    assert d["wind_ms"][:3] == ["4", "", "2"]
    assert d["precip_mm"][:3] == ["1.5", "0", "--"]
    assert d["rad_mj"][:3] == ["", "", "0.12"]


def test_design_temperature_is_an_annual_percentile(hours):
    """99.6 % of all the hours of a year, so 0.4 % x 8760 x 2 years = 70 hours of the record are colder."""
    t_d = design.design_temperature(hours, 99.6)
    t = np.sort(hours.t_c)
    assert t[69] <= t_d <= t[70]                       # between the 70th and 71st coldest hours


@pytest.mark.parametrize("cls", list(design.CLASSES))
def test_hourly_loads_add_up_to_the_monthly_models_energy(hours, cls):
    """Uncapped, a class's hourly load summed over the kept months of a mean year is the share of
    the annual demand the monthly model (v1.PROFILES) puts in those months."""
    load = design.class_load(hours, cls, None)
    if cls in design.FIXED_PEAK:                        # snow melting: its design output while it snows
        assert set(np.unique(load)) == {0.0, design.FIXED_PEAK[cls]}
        return
    expect = sum(p.weight * design._months_share(p.profile) for p in design.CLASSES[cls][0])
    assert load.sum() / 2 == pytest.approx(expect, rel=1e-9)
    capped = design.class_load(hours, cls, design.design_temperature(hours))
    assert capped.max() <= load.max() + 1e-12                       # the cap only lowers the coldest hours


def test_windows_and_days():
    hrs = synthetic_hours()
    office = design.class_load(hrs, "office", None)
    gh = design.class_load(hrs, "greenhouse", None)
    assert office[(hrs.clock >= 22) | (hrs.clock <= 7) & (hrs.clock >= 1)].max() == 0.0      # closed at night
    assert office[hrs.weekday >= 5].max() == 0.0                                               # and at weekends
    day = (hrs.clock > 7) & (hrs.clock <= 17)
    assert gh[day].max() == 0.0 and gh[~day].max() > 0                                         # night heating only


def test_upper_hull_is_exact_and_merging_stays_on_the_safe_side():
    rng = np.random.default_rng(1)
    pts = rng.random((800, 4)) ** 2
    hull = design.upper_hull(pts)
    F = rng.random((500, 4)) * (rng.random((500, 4)) < 0.7)
    full = (pts @ F.T).max(axis=0)
    assert np.allclose((pts[hull] @ F.T).max(axis=0), full, rtol=0, atol=1e-12)
    rows, groups = design.merge_hours(pts[hull], 5)
    assert len(rows) <= 5 and sorted(i for g in groups for i in g) == list(range(len(hull)))
    assert ((rows @ F.T).max(axis=0) >= full - 1e-12).all()


# -------------------------------------------------------------------------------------------- model
def test_users_without_hourly_data_keep_v2s_peak(hours):
    inst = instance([(0, 0)], [("fish", "aquaculture", (500, 0), 1800.0)])
    v2 = user_data(inst, Params(), SCENS)
    v3 = user_data(inst, hourly_params(), SCENS)
    assert v3.peak[0] == pytest.approx(v2.peak[0]) == pytest.approx(1800 / 8760 * PEAK_FACTOR["aquaculture"], rel=0.02)
    assert np.all(v3.psi[:, v3.cls[0]] == 1.0)


def test_a_shared_link_carries_what_its_users_draw_together(hours):
    """The greenhouse heats at night, the school by day. Central network: the first link carries the
    larger of the two in any hour, not their sum; the cheapest size that carries it is built, a size
    too small for the sum of the peaks. Sized for the sum, the school is not worth connecting."""
    inst = two_users()
    E = [(0, 1), (1, 2)]
    together = solve(inst, hourly_params(mode="central"), SCENS, edges=E)
    apart = solve(inst, hourly_params(mode="central", coincidence=False), SCENS, edges=E)
    assert together.connected == [0, 1] and apart.connected == [0]
    trunk = {r["link"]: r for r in link_design_loads(together)}[(0, 1)]
    assert trunk["coincident_mw"] < 0.75 * trunk["sum_of_peaks_mw"]
    P = together.P
    assert trunk["dn"] == P.sizes[smallest_size(P, trunk["coincident_mw"])].dn       # the cheapest size that carries it
    assert trunk["cap_mw"] < trunk["sum_of_peaks_mw"]                                 # too small for the sum
    assert together.expected_net > apart.expected_net


def test_central_heat_pump_is_sized_on_the_coincident_load(hours):
    inst = two_users()
    E = [(0, 1), (1, 2)]
    plan = solve(inst, hourly_params(mode="central"), SCENS, edges=E)
    assert plan.connected == [0, 1]
    c = plan.P.alpha * plan.ud.peak
    Z = np.zeros(plan.ud.psi.shape[1])
    np.add.at(Z, plan.ud.cls, c)
    assert plan.hp_central_mw[0] == pytest.approx(float((plan.ud.psi @ Z).max()))
    assert plan.hp_central_mw[0] < 0.8 * c.sum()                         # less than the sum of the peaks
    assert plan.capex_hp == pytest.approx(plan.P.hp_yen_per_mw_central * plan.hp_central_mw[0])
    alone = solve(inst, hourly_params(mode="central", coincidence=False), SCENS, edges=E)
    assert alone.hp_central_mw[0] == pytest.approx(c[alone.connected].sum())     # its users' peaks added up
    with pytest.raises(RuntimeError):            # its first link is too small for the sum of the peaks
        solve(inst, hourly_params(mode="central", coincidence=False), SCENS, edges=E, fix=plan.build())


def test_kernel_search_and_evaluation(hours):
    inst = small_shared()
    P = hourly_params(time_limit=30)
    plan = solve_kernel(inst, P, SCENS)
    again = evaluate(plan)
    assert again.expected_net == pytest.approx(plan.expected_net, rel=1e-6, abs=1.0)
    for r in link_design_loads(plan):
        assert r["coincident_mw"] <= r["cap_mw"] + 1e-6


@pytest.mark.parametrize("mode", ["ambient", "central"])
def test_a_plan_makes_a_feasible_start(hours, mode):
    """The start vector made from a plan, with its class loads F_ec and the central heat pump (Z_dc, H_d),
    meets every row and bound of the model, and the objective at it is minus the plan's net benefit."""
    inst = small_shared()
    P = hourly_params(mode=mode, time_limit=30)
    plan = solve(inst, P, SCENS)
    m = build_model(inst, P, SCENS)
    v = _start(m, plan, "expected", None, P)
    rows = m.A @ v
    assert (rows >= m.lo - 1e-7).all() and (rows <= m.hi + 1e-7).all()
    assert (v >= m.lb - 1e-9).all() and (v <= m.ub + 1e-9).all()
    prob = np.array([s.prob for s in SCENS])
    assert float((prob @ m.cost) @ v) == pytest.approx(-plan.expected_net, rel=1e-9, abs=1e-3)


@pytest.mark.parametrize("kw", [dict(formulation="extended"),
                                dict(formulation="extended", user_connection="decided")])
def test_hourly_sizing_needs_the_aggregated_formulation(hours, kw):
    with pytest.raises(ValueError, match="aggregated"):
        solve(two_users(), hourly_params(**kw), SCENS)


def test_road_heating_is_sized_on_its_design_output(hours):
    """20,000 m2 of road heating (v1's demand of 0.12 MWh per m2) is built for 250 W/m2: 5 MW."""
    from dcopt.heat.v1 import SNOW_MWH_PER_M2
    inst = instance([(0, 0)], [("snow", "snow", (500, 0), 20_000 * SNOW_MWH_PER_M2)])
    assert user_data(inst, hourly_params(), SCENS).peak[0] == pytest.approx(5.0)


def test_a_kind_of_user_can_stay_on_v2s_peak(hours):
    """Params.profile_class maps a kind to 'flat': the road heating keeps v2's peak factor and counts
    at that peak in every design hour (the sensitivity of experiments/heat_design_hours)."""
    from dcopt.heat.v1 import SNOW_MWH_PER_M2
    inst = instance([(0, 0)], [("snow", "snow", (500, 0), 20_000 * SNOW_MWH_PER_M2)])
    v2 = user_data(inst, Params(), SCENS)
    kept = user_data(inst, hourly_params(profile_class={**design.CLASS_OF_KIND, "snow": design.FLAT}), SCENS)
    assert kept.peak[0] == pytest.approx(v2.peak[0]) and kept.peak[0] < 5.0
    assert np.all(kept.psi[:, kept.cls[0]] == 1.0)
