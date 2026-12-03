"""Theme 5, first version (dcopt.heat.alternatives): each user takes the network, its own air-source or
ground-source heat pump, or stays on kerosene. Small synthetic instances, no map data."""
from dataclasses import replace

import numpy as np
import pytest
from synthetic import SCENS, small_two_dc, tiny

from dcopt.heat import alternatives as al
from dcopt.heat.network import Params, solve, solve_kernel, user_data
from dcopt.heat.v1 import KEROSENE_KWH_PER_L, TEMP

THEME1 = al.Setting(tariff="theme1", options=())


def test_field_calibration_returns_the_measured_cops():
    P = Params()
    field = al.PERFORMANCE["field"]
    air = replace(P, carnot_eff=field.air_eff).carnot_cop(45.0, -5.0 - P.approach_k)
    ground = replace(P, carnot_eff=field.ground_eff).carnot_cop(45.0, 10.0 - P.approach_k)
    assert air == pytest.approx(2.2, abs=1e-3)
    assert ground == pytest.approx(2.8, abs=1e-3)
    assert al.PERFORMANCE["rule"].air_eff == P.carnot_eff == 0.5


def test_tariffs_add_up_from_their_parts():
    full = al.TARIFFS["full"]
    assert full.energy_yen_kwh == pytest.approx(23.47 + 0.68 + 4.18)
    assert full.basic_yen_kw_year == pytest.approx(12 * 2970.10, abs=0.1)
    assert al.TARIFFS["theme1"].energy_yen_kwh is None and al.TARIFFS["theme1"].basic_yen_kw_year == 0.0
    assert al.Setting(tariff="theme1").params(Params()) == Params()
    assert al.Setting(tariff="energy").params(Params()).power_yen_kwh == pytest.approx(28.33)


def test_option_saving_adds_up_by_hand_for_one_user():
    inst, P = tiny(), Params()
    s = al.Setting(tariff="full", performance="field")
    Pt = s.params(P)
    ud = user_data(inst, Pt, SCENS)
    u = [x.kind for x in inst.users].index("hospital")
    o = al.option(inst, P, SCENS, "gshp", s, ud)
    cop = replace(Pt, carnot_eff=s.H.ground_eff).carnot_cop(60.0, 10.0 - Pt.approach_k)
    cap = Pt.alpha * ud.peak[u]
    bore_m = cap * 1e6 * (1 - 1 / cop) / 40.0
    capex = 150e6 * cap + 15_000 * bore_m
    annual = Pt.crf_hp * 150e6 * cap + Pt.crf * 15_000 * bore_m + s.T.basic_yen_kw_year * 1000 * cap / cop
    for w, sc in enumerate(SCENS):
        heat = ud.cap[u, :, w].sum()
        fuel = sc.kerosene_yen_l / (KEROSENE_KWH_PER_L * Pt.boiler_eff) * 1000
        expect = heat * fuel - Pt.power_yen_kwh * 1000 * heat / cop - annual
        assert o.saving[u, w] == pytest.approx(expect, rel=1e-9)
    assert o.capex[u] == pytest.approx(capex) and o.bore_m[u] == pytest.approx(bore_m)
    assert o.peak_kw[u] == pytest.approx(1000 * cap / cop)


def test_air_source_cop_follows_the_month():
    inst, P = tiny(), Params()
    o = al.option(inst, P, SCENS, "ashp", al.Setting(performance="rule"))
    u = [x.kind for x in inst.users].index("school")                   # 45 C
    jan, aug = o.cop[u, 0, 0], o.cop[u, 7, 0]
    assert jan == pytest.approx(0.5 * 318.15 / (45 - (TEMP[0] - 5)))
    assert aug > jan


@pytest.mark.parametrize("make", [tiny, small_two_dc])
def test_without_options_it_is_theme_1(make):
    """No options, no basic charge, no start: the same matrices and the same answer as theme 1."""
    inst, P = make(), Params(time_limit=30)
    ref = solve_kernel(inst, P, SCENS)
    cp = al.solve_choice_kernel(inst, P, SCENS, THEME1)
    assert cp.expected_net == pytest.approx(ref.expected_net, abs=1.0)
    assert np.array_equal(cp.plan.x, ref.x) and np.array_equal(cp.plan.y, ref.y)
    assert cp.kernel["links"] == ref.kernel["links"] and cp.kernel["of"] == ref.kernel["of"]
    m1 = al.build_choice_model(inst, P, SCENS, THEME1).m
    from dcopt.heat.network import build_model
    m0 = build_model(inst, P, SCENS)
    assert (m1.A != m0.A).nnz == 0 and np.array_equal(m1.cost, m0.cost)


@pytest.mark.parametrize("make", [tiny, small_two_dc])
def test_full_step_is_never_worse_and_tightens_the_bound(make):
    """Step 3, as in theme 1's solve_kernel: the full choice MILP on every candidate link, warm-started
    from the kernel's plan. Never worse than the kernel's plan, and its bound is at most the LP's."""
    inst, P = make(), Params(time_limit=30)
    s = al.Setting()
    kernel_only = al.solve_choice_kernel(inst, P, SCENS, s)
    full = al.solve_choice_kernel(inst, P, SCENS, s, full_time=30, full_rel_gap=1e-6)
    assert kernel_only.kernel["full_gap"] is None and kernel_only.kernel["full_status"] is None
    assert full.expected_net >= kernel_only.expected_net - 1e-6
    assert full.kernel["kernel_value"] == pytest.approx(kernel_only.expected_net, abs=1.0)
    assert full.kernel["bound"] <= kernel_only.kernel["bound"] + 1e-6
    assert full.kernel["gap"] <= kernel_only.kernel["gap"] + 1e-9
    assert full.kernel["full_gap"] is not None and full.kernel["full_gap"] <= 1e-4    # small cases: solved


def test_basic_charge_costs_each_connection_its_heat_pumps_peak():
    inst, P = tiny(), Params(time_limit=30)
    ref = solve(inst, P, SCENS)
    s = al.Setting(tariff="full", options=())
    Pt = s.params(P)
    kept = al.solve_choice(inst, P, SCENS, s, edges=ref.E, fix=ref.build(), design_peak=ref.ud.peak)
    re_priced = solve(inst, Pt, SCENS, edges=ref.E, fix=ref.build(), design_peak=ref.ud.peak)
    basic = s.T.basic_yen_kw_year * 1000 * Pt.alpha * ref.ud.peak * ref.ud.elec
    assert kept.expected_net == pytest.approx(re_priced.expected_net - float(basic @ ref.x), abs=1.0)


def test_one_option_per_user_and_never_worse_than_either_alone():
    inst = tiny()
    P = Params(time_limit=30)
    s = al.Setting(tariff="theme1", performance="rule")
    both = al.solve_choice(inst, P, SCENS, s)
    net_only = al.solve_choice(inst, P, SCENS, replace(s, options=()))
    own_only, _ = al.standalone_only(al.options(inst, P, SCENS, s), both.p)
    assert (both.plan.x + both.a.sum(axis=1) <= 1 + 1e-9).all()
    assert both.expected_net >= max(net_only.expected_net, own_only) - 1.0
    assert sum(both.counts().values()) == inst.U


def test_standalone_only_picks_each_users_best_option():
    inst, P = tiny(), Params()
    s = al.Setting(tariff="theme1", performance="rule", network=False)
    cp = al.solve_choice(inst, P, SCENS, s)
    total, ch = al.standalone_only(al.options(inst, P, SCENS, s), cp.p)
    assert cp.plan.x.sum() == 0
    assert cp.expected_net == pytest.approx(total, abs=1.0)
    assert cp.choice() == ch


def test_start_from_a_theme_1_plan_is_feasible_and_kept():
    inst, P = tiny(), Params(time_limit=30)
    ref = solve_kernel(inst, P, SCENS)
    s = al.Setting(tariff="full", performance="field")
    start = al.start_from(ref, inst, P, s)
    extra = [(a, b) for a, b, _, _ in ref.built]
    cp = al.solve_choice_kernel(inst, P, SCENS, s, extra_edges=extra, start=start)
    # the start is theme 1's build re-priced: the solver keeps it or finds better
    kept = al.solve_choice(inst, P, SCENS, s, edges=ref.E, fix={**ref.build(), "a": start.a}, design_peak=ref.ud.peak)
    assert cp.expected_net >= kept.expected_net - 1.0


def test_per_user_rows_and_summary():
    inst, P = tiny(), Params(time_limit=30)
    cp = al.solve_choice(inst, P, SCENS, al.Setting())
    rows = al.per_user(cp)
    assert [r["choice"] for r in rows] == cp.choice()
    assert all(set(r) >= {"ashp", "gshp", "design_mw", "supply_c"} for r in rows)
    s = cp.summary()
    assert s["expected_net_m"] == pytest.approx(s["network_net_m"] + s["standalone_net_m"])
    assert sum(s["counts"].values()) == inst.U
