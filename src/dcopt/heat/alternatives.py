"""Theme 5, first version: data-center heat against each building's own heat pump.

Theme 1 values the network against kerosene. A user has other choices: its own air-source heat pump
(ASHP) or its own ground-source heat pump (GSHP). Here every candidate user of theme 1 takes exactly
one of four options: a connection to the data-center network, its own ASHP, its own GSHP, or the
kerosene boiler it has (the reference, saving 0). The network part is theme 1's model as
dcopt.heat.network.build_model builds it, unchanged; this module appends one binary per user and
stand-alone option, one row per user, and the stand-alone savings:

  max  sum_w p_w [ N_w(y, x, z, s) - B sum_u e_u x_u + sum_{u,k} S_ukw a_uk ]
  s.t. theme 1's constraints (C1)-(C7)
       x_u + sum_k a_uk <= 1                                   (one option per user)
       a_uk in {0, 1}

  N_w    theme 1's net benefit of the network in scenario w (deliveries valued at the tariff's
         energy price)
  e_u    kW of electricity user u's heat pump on the network draws at its design load
         (0 when the user takes the loop's heat directly)
  B      the basic charge, yen per kW and year (0 under theme 1's convention)
  S_ukw  user u's own heat pump of kind k against kerosene, yen per year in scenario w:
           sum_t H_utw (f_w - 1000 c / COP_ukt + carbon) - annuity of the investment - B e_uk
         H_utw: the heat the user's design load can deliver in month t (theme 1's cap_utw, the same
         sizing as a network connection); f_w: kerosene saved per MWh; c: energy price per kWh;
         COP_ukt: the month's COP; e_uk: kW at the design day

The stand-alone savings are constants, so the model stays theme 1's two-stage stochastic MILP with
U x K more binaries. It is solved by the same LP-guided kernel search as theme 1 (solve_kernel).
With no options and no basic charge it is theme 1's model, row for row and column for column.

Heat pumps, one rule for all. COP = min(cap, eta x T_hot / (T_hot - (T_source - approach))), theme
1's rule (Params.carnot_cop), with the source at the loop (30 C), the ground (10 C) or the month's
outdoor air. PERFORMANCE holds two values of eta for the stand-alone heat pumps: theme 1's 0.5
("rule"), and values calibrated to the two Hokkaido field measurements found ("field": an air-source
unit at a COP of 2.2 at -5 C, defrost included; a ground-source system at 2.8 with its circulation
pumps). The network's heat pumps keep theme 1's rule in both, and theme 1 counts no
pumping on the loop, so the "field" case leans toward the network. Sources and limits:
docs/heat-alternatives.md.

Electricity, two tariffs (TARIFFS). "theme1": 25 yen/kWh and no basic charge, theme 1's published
convention. "full": Hokkaido Electric Power's high-voltage business tariff from 2026-11-01 with the
fuel-cost adjustment of December 2026 and the renewable-energy levy, tax included, and its basic
charge on each heat pump's design-day demand, applied to every option alike.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace

import numpy as np
import scipy.sparse as sp

from dcopt.heat.ground import GROUND_C
from dcopt.heat.network import (
    Instance,
    Model,
    Params,
    Plan,
    Scenario,
    T,
    _run,
    _start,
    _with_objective,
    build_model,
    candidate_edges,
    user_data,
)
from dcopt.heat.v1 import KEROSENE_KG_CO2_PER_L, KEROSENE_KWH_PER_L, TEMP

# ------------------------------------------------------------------------------------- the inputs
URL = {
    "tariff": "https://www.hepco.co.jp/hokudengas/pdf/price_revise_261101.pdf",
    "fuel_adj": "https://www.hepco.co.jp/business/price/system/pdf/b_adjustmentprice_2612.pdf",
    "hro457": "https://www.hro.or.jp/upload/54184/R6_report457.pdf",
    "nedo_gshp": "https://www.nedo.go.jp/content/100957792.pdf",
    "moe_ground": "https://www.env.go.jp/press/files/jp/19632.pdf",
    "moe_ground_temp": "https://www.env.go.jp/water/jiban/post_117.html",
}

# Hokkaido Electric Power, 業務用電力 (general, high voltage), from 2026-11-01, tax included; the unit
# prices leave out the fuel-cost adjustment and the renewable-energy levy (URL["tariff"]).
HV_BASIC_YEN_KW_MONTH = 2_970.10
HV_ENERGY_YEN_KWH = 23.47
FUEL_ADJ_YEN_KWH = 0.68          # high voltage, December 2026 (URL["fuel_adj"])
LEVY_YEN_KWH = 4.18              # renewable-energy levy, bills of May 2026 to April 2027 (URL["tariff"])

# Field calibration of the stand-alone heat pumps (docs/heat-alternatives.md)
# an air-source unit: COP 2.2 at a day's mean outdoor temperature of -5 C on the report's fitted line (HRO report
# 457, fig. 5; defrost included), taken at a 45 C supply
AIR_FIELD = (2.2, -5.0, 45.0)
# a ground-source system: COP about 2.8 with its circulation pumps over one heating season (NEDO, Sapporo office),
# taken at 45 C, the highest supply temperature tested there
GROUND_FIELD = (2.8, 45.0)
DESIGN_DAY_C = -8.8              # mean of each year's lowest daily mean temperature, Sapporo 1991-2020 (data/jma)
BORE_W_PER_M = 40.0              # heat extracted per metre of borehole, "40w/m 程度" (URL["moe_ground"])
BORE_YEN_M = 15_000.0            # double-U borehole, the cost assumed in a Hokkaido project (URL["nedo_gshp"])


@dataclass(frozen=True)
class Tariff:
    key: str
    ja: str
    en: str
    energy_yen_kwh: float | None     # None: Params.power_yen_kwh (theme 1's convention)
    basic_yen_kw_year: float


TARIFFS = {
    "theme1": Tariff("theme1", "テーマ1の前提：25円/kWh、基本料金なし", "Theme 1's convention: 25 yen/kWh, no basic charge",
                     None, 0.0),
    "energy": Tariff("energy", "高圧の業務用電力の従量分のみ（2026年12月、税込、基本料金なし）",
                     "High-voltage business tariff, December 2026, tax included, energy part only (no basic charge)",
                     round(HV_ENERGY_YEN_KWH + FUEL_ADJ_YEN_KWH + LEVY_YEN_KWH, 2), 0.0),
    "full": Tariff("full", "高圧の業務用電力（2026年12月、税込、基本料金つき）",
                   "High-voltage business tariff, December 2026, tax included, with the basic charge",
                   round(HV_ENERGY_YEN_KWH + FUEL_ADJ_YEN_KWH + LEVY_YEN_KWH, 2), round(12 * HV_BASIC_YEN_KW_MONTH, 1)),
}


def _calibrated(cop: float, supply_c: float, source_c: float, approach_k: float) -> float:
    """The share of Carnot at which theme 1's rule gives `cop` (the inverse of Params.carnot_cop)."""
    return cop * (supply_c - (source_c - approach_k)) / (supply_c + 273.15)


@dataclass(frozen=True)
class Performance:
    key: str
    ja: str
    en: str
    air_eff: float       # share of Carnot of an air-source heat pump, defrost and fans included
    ground_eff: float    # share of Carnot of a ground-source system, circulation pumps included


_APPROACH = Params().approach_k
PERFORMANCE = {
    "rule": Performance("rule", "テーマ1の規則（カルノー効率の50%）", "Theme 1's rule (50 % of Carnot)", 0.5, 0.5),
    "field": Performance("field", "北海道の実測に合わせる", "Calibrated to Hokkaido field data",
                         round(_calibrated(AIR_FIELD[0], AIR_FIELD[2], AIR_FIELD[1], _APPROACH), 4),
                         round(_calibrated(GROUND_FIELD[0], GROUND_FIELD[1], GROUND_C, _APPROACH), 4)),
}

OPTIONS = {
    "ashp": ("自前の空気熱ヒートポンプ", "Own air-source heat pump"),
    "gshp": ("自前の地中熱ヒートポンプ", "Own ground-source heat pump"),
}
CHOICES = {
    "network": ("データセンターの導管網", "Data-center network"),
    **OPTIONS,
    "kerosene": ("灯油のまま", "Kerosene (as today)"),
}


@dataclass(frozen=True)
class Setting:
    """One case of the comparison: tariff, heat-pump performance, and which options are offered."""
    tariff: str = "full"
    performance: str = "field"
    options: tuple[str, ...] = ("ashp", "gshp")    # () for theme 1 alone
    network: bool = True                            # False: only the stand-alone options
    hp_yen_per_mw: float | None = None              # stand-alone heat pump; None: Params.hp_yen_per_mw_user
    bore_yen_m: float = BORE_YEN_M
    bore_w_per_m: float = BORE_W_PER_M
    ground_c: float = GROUND_C
    design_day_c: float = DESIGN_DAY_C

    @property
    def T(self) -> Tariff:
        return TARIFFS[self.tariff]

    @property
    def H(self) -> Performance:
        return PERFORMANCE[self.performance]

    def params(self, P: Params) -> Params:
        """Theme 1's parameters with the tariff's energy price."""
        e = self.T.energy_yen_kwh
        return P if e is None else replace(P, power_yen_kwh=e)


# ------------------------------------------------------------------------------ stand-alone options
@dataclass
class Option:
    """Each user's own heat pump of one kind, against kerosene (arrays over users u and scenarios w)."""
    key: str
    cop: np.ndarray          # U x T x W, the month's COP
    heat: np.ndarray         # U x W, MWh a year delivered (the rest stays on kerosene)
    elec: np.ndarray         # U x W, MWh of electricity a year
    capacity: np.ndarray     # U, MW of heat (theme 1's design load, alpha x peak)
    peak_kw: np.ndarray      # U, kW of electricity at the design day
    capex: np.ndarray        # U, yen: the heat pump and, for ground source, the boreholes
    bore_m: np.ndarray       # U, metres of borehole (0 for air source)
    annual_cost: np.ndarray  # U, yen a year: annuities of the investment (after the subsidy) and the basic charge
    saving: np.ndarray       # U x W, yen a year against kerosene: S_ukw
    co2: np.ndarray          # U x W, t CO2 avoided a year


def outdoor_c(scens: list[Scenario]) -> np.ndarray:
    """T x W monthly mean outdoor temperature: the scenario's weather year, or the Sapporo normals."""
    return np.array([list(sc.weather.t_month) if sc.weather is not None else list(TEMP) for sc in scens]).T


def option(inst: Instance, P: Params, scens: list[Scenario], key: str, setting: Setting,
           ud=None) -> Option:
    """S_ukw and its parts for every user, with theme 1's demand, sizing, fuel and CO2 rules."""
    Pt = setting.params(P)
    ud = ud if ud is not None else user_data(inst, Pt, scens)
    U, Wn = inst.U, len(scens)
    supply = np.array([Pt.supply_c[u.kind] for u in inst.users])
    if key == "ashp":
        rule = replace(Pt, carnot_eff=setting.H.air_eff)
        src = outdoor_c(scens)                                                    # T x W
        cop = np.array([[[rule.carnot_cop(supply[u], src[t, w] - Pt.approach_k) for w in range(Wn)]
                         for t in range(T)] for u in range(U)])
        cop_design = np.array([rule.carnot_cop(supply[u], setting.design_day_c - Pt.approach_k) for u in range(U)])
    elif key == "gshp":
        rule = replace(Pt, carnot_eff=setting.H.ground_eff)
        cop_design = np.array([rule.carnot_cop(supply[u], setting.ground_c - Pt.approach_k) for u in range(U)])
        cop = np.repeat(np.repeat(cop_design[:, None, None], T, axis=1), Wn, axis=2)
    else:
        raise ValueError(f"unknown option {key!r}; use one of {list(OPTIONS)}")
    capacity = Pt.alpha * ud.peak                                                 # MW of heat
    heat_t = ud.cap                                                               # U x T x W, MWh
    elec_t = heat_t / cop
    fuel = np.array([Pt.fuel_yen_per_mwh(sc.kerosene_yen_l) for sc in scens])    # W, yen per MWh
    fuel_t = KEROSENE_KG_CO2_PER_L / (KEROSENE_KWH_PER_L * Pt.boiler_eff)        # t CO2 per MWh of heat
    co2 = (heat_t * fuel_t - elec_t * Pt.grid_t_per_mwh).sum(axis=1)             # U x W
    value = (heat_t * fuel[None, None, :]).sum(axis=1) - Pt.power_yen_kwh * 1000 * elec_t.sum(axis=1) \
        + Pt.carbon_yen_t * co2
    hp_rate = setting.hp_yen_per_mw if setting.hp_yen_per_mw is not None else Pt.hp_yen_per_mw_user
    hp = hp_rate * capacity
    if key == "gshp":
        bore_m = capacity * 1e6 * (1 - 1 / cop_design) / setting.bore_w_per_m      # the ground's share at the design load
    else:
        bore_m = np.zeros(U)
    bore = setting.bore_yen_m * bore_m
    peak_kw = 1000 * capacity / cop_design
    annual = Pt.own * (Pt.crf_hp * hp + Pt.crf * bore) + setting.T.basic_yen_kw_year * peak_kw
    return Option(key, cop, heat_t.sum(axis=1), elec_t.sum(axis=1), capacity, peak_kw, hp + bore, bore_m, annual,
                  value - annual[:, None], co2)


def options(inst: Instance, P: Params, scens: list[Scenario], setting: Setting, ud=None) -> list[Option]:
    return [option(inst, P, scens, k, setting, ud) for k in setting.options]


def network_peak_kw(inst: Instance, P: Params, ud) -> np.ndarray:
    """U, kW of electricity each user's heat pump on the network draws at its design load (theme 1's
    sizing; 0 for users that take the loop's heat directly). In central mode, the user's share of the
    central heat pump."""
    return 1000 * P.alpha * ud.peak * ud.elec


# ------------------------------------------------------------------------------------------ model
@dataclass
class ChoiceModel:
    m: Model                 # theme 1's model with the option columns and the linking rows appended
    n_net: int               # theme 1's variables (m.off["n"]); the options follow at m.off["a"]
    keys: list[str]
    opts: list[Option]
    basic_x: np.ndarray      # U, yen a year of basic charge added to each connection x_u


def build_choice_model(inst: Instance, P: Params, scens: list[Scenario], setting: Setting, *,
                       edges: list[tuple[int, int]] | None = None, fix: dict | None = None,
                       off: tuple | list = (), design_peak: np.ndarray | None = None) -> ChoiceModel:
    """Theme 1's model (build_model, with the tariff's energy price) plus the stand-alone options."""
    if P.user_connection == "decided":
        raise ValueError("theme 5 uses theme 1's default user_connection='sized'")
    Pt = setting.params(P)
    U = inst.U
    off = sorted(set(off) | (set(range(U)) if not setting.network else set()))
    m = build_model(inst, Pt, scens, edges=edges, fix=fix, off=off, design_peak=design_peak)
    n_net, ox = m.off["n"], m.off["x"]
    basic_x = setting.T.basic_yen_kw_year * network_peak_kw(inst, Pt, m.ud)
    cost = m.cost.copy()
    cost[:, ox:ox + U] += basic_x[None, :]
    opts = options(inst, P, scens, setting, m.ud)
    nk = len(opts)
    if nk == 0:
        mm = replace(m, cost=cost)
        mm.off = dict(m.off, a=n_net)
        return ChoiceModel(mm, n_net, [], [], basic_x)
    nA = U * nk
    S = np.stack([o.saving for o in opts], axis=1)                         # U x K x W
    cost = np.hstack([cost, -S.reshape(nA, -1).T])                         # minus the net benefit, per scenario
    # (one option per user) x_u + sum_k a_uk <= 1
    rows = np.concatenate([np.arange(U), np.repeat(np.arange(U), nk)])
    cols = np.concatenate([ox + np.arange(U), n_net + np.arange(nA)])
    link = sp.csr_matrix((np.ones(rows.size), (rows, cols)), shape=(U, n_net + nA))
    A = sp.vstack([sp.hstack([m.A, sp.csr_matrix((m.A.shape[0], nA))]), link]).tocsr()
    lb, ub = np.r_[m.lb, np.zeros(nA)], np.r_[m.ub, np.ones(nA)]
    if fix is not None and "a" in fix:
        lb[n_net:] = ub[n_net:] = np.asarray(fix["a"], float).ravel()
    mm = Model(cost, A, np.r_[m.lo, np.full(U, -np.inf)], np.r_[m.hi, np.ones(U)], lb, ub,
               np.r_[m.integrality, np.ones(nA)], dict(m.off, a=n_net), m.E, m.ud, m.Wc,
               None if m.tie is None else np.r_[m.tie, np.zeros(nA)])
    return ChoiceModel(mm, n_net, [o.key for o in opts], opts, basic_x)


# ------------------------------------------------------------------------------------------- plans
@dataclass
class ChoicePlan:
    """The network part as theme 1's Plan (its `net` leaves out the basic charge) and the options taken."""
    plan: Plan
    a: np.ndarray            # U x K, 0/1
    keys: list[str]
    opts: list[Option]
    basic_x: np.ndarray      # U, yen a year
    setting: Setting
    status: str
    seconds: float
    gap: float | None
    kernel: dict | None = None

    @property
    def p(self) -> np.ndarray:
        return self.plan.p

    @property
    def network_net(self) -> np.ndarray:            # W
        return self.plan.net - float(self.basic_x @ self.plan.x)

    @property
    def standalone_net(self) -> np.ndarray:         # W
        if not self.keys:
            return np.zeros(len(self.plan.scens))
        return sum(self.a[:, k] @ o.saving for k, o in enumerate(self.opts))

    @property
    def net(self) -> np.ndarray:                    # W
        return self.network_net + self.standalone_net

    @property
    def expected_net(self) -> float:
        return float(self.p @ self.net)

    def choice(self) -> list[str]:
        out = []
        for u in range(self.plan.inst.U):
            if self.plan.x[u] > 0.5:
                out.append("network")
            elif self.keys and self.a[u].max() > 0.5:
                out.append(self.keys[int(np.argmax(self.a[u]))])
            else:
                out.append("kerosene")
        return out

    def counts(self) -> dict[str, int]:
        ch = self.choice()
        return {k: ch.count(k) for k in CHOICES}

    def _by_option(self, attr: str) -> np.ndarray:
        """W (or a scalar for per-user constants): the stand-alone options' total of `attr`."""
        tot = 0.0
        for k, o in enumerate(self.opts):
            v = getattr(o, attr)
            tot = tot + (self.a[:, k] @ v)
        return tot

    def summary(self) -> dict:
        """Expected values (scenario-weighted) of what the comparison reports for one plan."""
        pl, p = self.plan, self.p

        def own(attr: str) -> float:
            if not self.keys:
                return 0.0
            v = np.asarray(self._by_option(attr), float)
            return float(p @ v) if v.ndim else float(v)

        basic_own = float(sum(self.a[:, k] @ (self.setting.T.basic_yen_kw_year * o.peak_kw)
                              for k, o in enumerate(self.opts))) if self.keys else 0.0
        return {
            "expected_net_m": self.expected_net / 1e6,
            "worst_net_m": float(self.net.min()) / 1e6,
            "network_net_m": float(p @ self.network_net) / 1e6,
            "standalone_net_m": float(p @ self.standalone_net) / 1e6,
            "counts": self.counts(),
            "pipe_km": pl.pipe_m / 1000,
            "investment_m": {"network": pl.capex / 1e6, "standalone": own("capex") / 1e6},
            "heat_mwh": {"network": float(p @ pl.delivered), "standalone": own("heat")},
            "electricity_mwh": {"network": float(p @ pl.electricity), "standalone": own("elec")},
            "peak_mw": {"network": network_peak_from_plan(self) / 1000, "standalone": own("peak_kw") / 1000},
            "co2_t": {"network": float(p @ pl.co2), "standalone": own("co2")},
            "basic_charge_m": {"network": float(self.basic_x @ pl.x) / 1e6, "standalone": basic_own / 1e6},
            "status": self.status, "seconds": self.seconds, "kernel": self.kernel,
        }


def network_peak_from_plan(cp: ChoicePlan) -> float:
    """kW of electricity the connected users' heat pumps draw at their design load."""
    pl = cp.plan
    return float(network_peak_kw(pl.inst, pl.P, pl.ud) @ pl.x)


def standalone_only(opts: list[Option], p: np.ndarray) -> tuple[float, list[str]]:
    """With no network: each user takes the option with the best expected saving, or stays on kerosene.
    Separable by user, so no solver is needed. Returns the expected total (yen a year) and the choices."""
    if not opts:
        return 0.0, []
    E = np.stack([o.saving @ p for o in opts], axis=1)                    # U x K
    best = E.argmax(axis=1)
    keep = E.max(axis=1) > 0
    return float(E.max(axis=1)[keep].sum()), [opts[k].key if ok else "kerosene" for k, ok in zip(best, keep)]


def _built_only(plan: Plan) -> Plan:
    """The plan with its candidate links cut to the ones it builds (no heat runs on the others), so that
    it can start a model whose links include those."""
    keep = [j for j in range(len(plan.E)) if plan.y[j].max() > 0.5]
    n = len(plan.E)
    return replace(plan, E=[plan.E[j] for j in keep], y=plan.y[keep],
                   g=plan.g[:, keep + [j + n for j in keep]] if plan.g.size else plan.g)


def solve_choice(inst: Instance, P: Params, scens: list[Scenario], setting: Setting, *,
                 edges: list[tuple[int, int]] | None = None, off: tuple | list = (), fix: dict | None = None,
                 start: ChoicePlan | Plan | None = None, design_peak: np.ndarray | None = None) -> ChoicePlan:
    """Build and solve the choice model for the expected net benefit (theme 1's `solve`, with the options).
    `start`: a plan on a subset of the links and the same scenarios (theme 1's Plan: no options taken;
    a ChoicePlan: its options), used as a MIP start."""
    t0 = time.perf_counter()
    Pt = setting.params(P)
    cm = build_choice_model(inst, P, scens, setting, edges=edges, fix=fix, off=off, design_peak=design_peak)
    m = cm.m
    c, A, lo, hi, lb, ub, integ = _with_objective(m, scens, "expected", None, 1e-4)
    v0 = None
    if start is not None:
        base = _built_only(start.plan if isinstance(start, ChoicePlan) else start)
        missing = [e for e in base.E if e not in set(m.E)]
        if missing:
            raise ValueError(f"the start uses links the model does not have: {missing[:5]}; pass them as extra_edges")
        v0 = _start(m, base, "expected", None, Pt)
        if cm.keys:
            a0 = start.a if isinstance(start, ChoicePlan) else np.zeros((inst.U, len(cm.keys)))
            v0 = np.r_[v0, np.asarray(a0, float).ravel()]
    res = _run(c, A, lo, hi, lb, ub, integ, Pt, v0)
    xv, o = res["x"], m.off
    U, D, nE, K, Wn = inst.U, inst.D, len(m.E), len(Pt.sizes), len(scens)
    nv = o["n"]
    y = (xv[o["y"]:o["x"]].reshape(nE, K) > 0.5).astype(float)
    xs = (xv[o["x"]:o["z"]] > 0.5).astype(float)
    z = xv[o["z"]:o["g"]].reshape(U, D)
    assign = np.where(xs > 0.5, z.argmax(axis=1), -1) if U else np.zeros(0, int)
    s = np.clip(xv[o["s"]:nv].reshape(U, D, T, Wn), 0.0, None)
    g = xv[o["g"]:o["s"]].reshape(U, 2 * nE, -1).sum(axis=2) if nE else np.zeros((U, 0))
    seconds = time.perf_counter() - t0
    plan = Plan(inst, Pt, list(scens), m.E, y, xs, assign, s, g, m.ud, m.Wc, res["status"], seconds, res["gap"])
    plan.dual_bound = -res["bound"]
    nk = len(cm.keys)
    a = (xv[nv:nv + U * nk].reshape(U, nk) > 0.5).astype(float) if nk else np.zeros((U, 0))
    return ChoicePlan(plan, a, cm.keys, cm.opts, cm.basic_x, setting, res["status"], seconds, res["gap"])


def solve_choice_kernel(inst: Instance, P: Params, scens: list[Scenario], setting: Setting, *,
                        extra_edges: list[tuple[int, int]] | None = None, kernel_time: float | None = None,
                        full_time: float | None = 0.0, full_rel_gap: float | None = None,
                        threshold: float = 1e-6, off: tuple | list = (),
                        start: ChoicePlan | Plan | None = None) -> ChoicePlan:
    """Theme 1's LP-guided kernel search (network.solve_kernel) on the choice model. 1) The LP relaxation
    on every candidate link bounds the optimum. 2) The MILP runs on the links the LP uses plus
    `extra_edges`. 3) Optionally (full_time > 0, or None for P.time_limit) the full choice MILP on every
    candidate link, warm-started from that plan, to the relative gap `full_rel_gap` (P.mip_rel_gap if
    None): a better plan and a tighter bound, never worse than step 2. With no options, no basic charge,
    no start and no step 3, it repeats theme 1's solve_kernel exactly."""
    t0 = time.perf_counter()
    Pt = setting.params(P)
    extra = {e for e in (extra_edges or []) if np.isfinite(inst.dist[e])}
    E = sorted(set(candidate_edges(inst, Pt)) | extra)
    cm = build_choice_model(inst, P, scens, setting, edges=E, off=off)
    c, A, lo, hi, lb, ub, integ = _with_objective(cm.m, scens, "expected", None, 1e-4)
    res = _run(c, A, lo, hi, lb, ub, integ, Pt, None, relax=True)
    K = len(Pt.sizes)
    ysum = res["x"][:len(cm.m.E) * K].reshape(len(cm.m.E), K).sum(axis=1)
    lp_bound = -res["obj"]
    kernel = [e for e, v in zip(cm.m.E, ysum) if v > threshold or e in extra]
    Pk = replace(P, time_limit=kernel_time if kernel_time is not None else P.time_limit)
    best = solve_choice(inst, Pk, scens, setting, edges=kernel, off=off, start=start)
    first_value, first_seconds = best.expected_net, best.seconds
    bound, full = lp_bound, None
    if full_time is None or full_time > 0:
        Pf = replace(P, time_limit=full_time if full_time is not None else P.time_limit,
                     mip_rel_gap=full_rel_gap if full_rel_gap is not None else P.mip_rel_gap)
        full = solve_choice(inst, Pf, scens, setting, edges=list(cm.m.E), off=off, start=best)
        bound = min(bound, full.plan.dual_bound)
        if full.expected_net >= first_value - 1e-6:
            best = full
    value = best.expected_net
    best.kernel = {"links": len(kernel), "of": len(cm.m.E), "kernel_value": first_value,
                   "kernel_seconds": first_seconds, "bound": bound,
                   "gap": (bound - value) / max(abs(bound), 1e-9),
                   "full_gap": full.gap if full is not None else None,
                   "full_status": full.status if full is not None else None,
                   "full_seconds": full.seconds if full is not None else None}
    best.seconds = time.perf_counter() - t0
    return best


def start_from(plan: Plan, inst: Instance, P: Params, setting: Setting) -> ChoicePlan:
    """A theme 1 plan with the best stand-alone option (if it saves anything) for every user it leaves
    out: a feasible start for solve_choice, and the comparison 'theme 1's network kept, the others choose'."""
    Pt = setting.params(P)
    opts = options(inst, P, plan.scens, setting)       # the user data of P (its alpha), as the choice model has it
    p = plan.p
    a = np.zeros((inst.U, len(opts)))
    if opts:
        E = np.stack([o.saving @ p for o in opts], axis=1)
        for u in range(inst.U):
            if plan.x[u] < 0.5 and E[u].max() > 0:
                a[u, int(E[u].argmax())] = 1.0
    basic_x = setting.T.basic_yen_kw_year * network_peak_kw(inst, Pt, user_data(inst, Pt, plan.scens))
    return ChoicePlan(plan, a, [o.key for o in opts], opts, basic_x, setting, plan.status, plan.seconds, plan.gap)


def per_user(cp: ChoicePlan) -> list[dict]:
    """One row per candidate user: demand, design load, each option's expected saving and what it took."""
    pl, p = cp.plan, cp.p
    uv = pl.user_value()
    ch = cp.choice()
    rows = []
    for u, site in enumerate(pl.inst.users):
        row = {"key": site.key, "name": site.name, "name_en": site.name_en, "kind": site.kind,
               "annual_mwh": float(site.annual_mwh), "design_mw": float(pl.P.alpha * pl.ud.peak[u]),
               "supply_c": pl.P.supply_c[site.kind], "network_cop": pl.ud.cop[u],
               "choice": ch[u], "network_value_m": float(uv[u]) / 1e6 if pl.x[u] > 0.5 else None}
        for o in cp.opts:
            heat = float(p @ o.heat[u])
            row[o.key] = {"saving_m": float(p @ o.saving[u]) / 1e6, "capex_m": float(o.capex[u]) / 1e6,
                          "seasonal_cop": heat / float(p @ o.elec[u]) if heat > 0 else None,
                          "design_cop": 1000 * float(o.capacity[u]) / float(o.peak_kw[u]) if o.peak_kw[u] > 0 else None,
                          "bore_km": float(o.bore_m[u]) / 1000}
        rows.append(row)
    return rows


def cop_table(P: Params | None = None, setting: Setting | None = None) -> list[dict]:
    """COPs of the three heat pumps for each supply temperature in the model, as the docs show them."""
    P, setting = P or Params(), setting or Setting()
    rows = []
    for need in sorted({float(v) for v in P.supply_c.values()}):
        r = {"supply_c": need, "loop": None if need <= P.network_c - P.direct_margin_k
             else P.carnot_cop(need, P.network_c - P.approach_k)}
        for key, perf in PERFORMANCE.items():
            air = replace(P, carnot_eff=perf.air_eff)
            ground = replace(P, carnot_eff=perf.ground_eff)
            r[key] = {"air_jan": air.carnot_cop(need, TEMP[0] - P.approach_k),
                      "air_design_day": air.carnot_cop(need, setting.design_day_c - P.approach_k),
                      "ground": ground.carnot_cop(need, setting.ground_c - P.approach_k)}
        rows.append(r)
    return rows


def yen_per_mwh(annual_cost: float, energy_cost: float, heat_mwh: float) -> float:
    """Cost of the heat delivered, yen per MWh: (annual capital and fixed charges + energy) / heat."""
    return (annual_cost + energy_cost) / heat_mwh if heat_mwh > 0 else math.inf


__all__ = [
    "CHOICES",
    "OPTIONS",
    "PERFORMANCE",
    "TARIFFS",
    "URL",
    "ChoiceModel",
    "ChoicePlan",
    "Option",
    "Performance",
    "Setting",
    "Tariff",
    "build_choice_model",
    "cop_table",
    "network_peak_kw",
    "option",
    "options",
    "outdoor_c",
    "per_user",
    "solve_choice",
    "solve_choice_kernel",
    "standalone_only",
    "start_from",
    "yen_per_mwh",
]
