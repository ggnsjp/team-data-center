"""Theme 5, first version: data-center heat against each building's own heat pump (docs/heat-alternatives.md).

E0  Theme 1 as published: the seeded regional plan (network.seeded_plan), and the same plan found again
    by theme 5's solver with the options switched off. The two must agree.
E1  Every candidate user takes the network, its own air-source or ground-source heat pump, or stays on
    kerosene. Three tariffs x two heat-pump performances (dcopt.heat.alternatives.TARIFFS, PERFORMANCE),
    each with: the network alone (theme 1 re-priced), the options alone (no network), both (the choice
    model), and theme 1's network kept while the other users choose. For theme 1's 13 users, the cost
    of their heat under each option. The same on today's facilities alone (the assumed sites without
    demand) for two of the cases.

Writes results/heat_alternatives/<timestamp>/results.json and tables.md (the tables of the docs page).
About 6 minutes (345 s) on a 32-thread machine with HiGHS, 45 s with Gurobi; like every kernel-search result
of theme 1, the plans can move slightly with the solver, the machine and the number of threads. With Gurobi and
--full-time 600, the full MILP after each kernel search proves every plan optimal (663 s on that machine).

Run: uv run python experiments/heat_alternatives/run.py      (DCOPT_SOLVER=gurobi to solve with Gurobi;
     add --full-time 600 for the proof)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from dcopt.common import provenance
from dcopt.common.geo import use_overpass_mirror
from dcopt.heat import alternatives as al
from dcopt.heat.network import (
    Instance,
    Params,
    build_instance,
    default_scenarios,
    ishikari_sources,
    seeded_plan,
    solver_name,
)
from dcopt.heat.v1 import ishikari_sites

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "heat_alternatives"
sys.path.insert(0, str(ROOT / "scripts"))
from export_heat_network_v2 import ASSUMED

TARIFF_KEYS = ("theme1", "energy", "full")
PERF_KEYS = ("rule", "field")
TODAY_CASES = (("theme1", "rule"), ("full", "field"))
MAIN = ("full", "field")
# every heat pump (on the network or the user's own) and the pipes sized for this share of the design
# load, the rest left to the kerosene boiler (theme 1's alpha); a sensitivity, not a design rule
SIZING_CASES = ((MAIN, 0.6),)


def today(inst: Instance) -> Instance:
    """The instance with the assumed sites left without demand (the plan on today's facilities)."""
    return replace(inst, users=[replace(u, annual_mwh=0.0) if u.kind in ASSUMED else u for u in inst.users])


def plain(x):
    """JSON for numpy values."""
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    if isinstance(x, np.ndarray):
        return [plain(v) for v in x.tolist()]
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    return x


def describe(cp: al.ChoicePlan) -> dict:
    out = cp.summary()
    out["choice"] = cp.choice()
    out["sites"] = len(cp.plan.connected)
    return out


def heat_cost(cp: al.ChoicePlan, users: list[int]) -> dict:
    """For a set of users, the cost of their heat (yen per kWh) under each option, on the same footing:
    the network as the plan builds it, or each user's own heat pump of each kind; and kerosene."""
    pl, p, Pt = cp.plan, cp.p, cp.plan.P
    out = {}
    heat = float(p @ pl.delivered)
    energy = Pt.power_yen_kwh * 1000 * float(p @ pl.electricity)
    basic = float(cp.basic_x @ pl.x)
    out["network"] = {"heat_mwh": heat, "yen_kwh": (pl.annual_cost + basic + energy) / heat / 1000 if heat else None,
                      "capital_yen_kwh": pl.annual_cost / heat / 1000 if heat else None,
                      "basic_yen_kwh": basic / heat / 1000 if heat else None,
                      "energy_yen_kwh": energy / heat / 1000 if heat else None}
    for o in cp.opts:
        h = float(sum(p @ o.heat[u] for u in users))
        e = Pt.power_yen_kwh * 1000 * float(sum(p @ o.elec[u] for u in users))
        basic_o = cp.setting.T.basic_yen_kw_year * float(sum(o.peak_kw[u] for u in users))
        annual = float(sum(o.annual_cost[u] for u in users))
        out[o.key] = {"heat_mwh": h, "yen_kwh": (annual + e) / h / 1000 if h else None,
                      "capital_yen_kwh": (annual - basic_o) / h / 1000 if h else None,
                      "basic_yen_kwh": basic_o / h / 1000 if h else None, "energy_yen_kwh": e / h / 1000 if h else None,
                      "capex_m": float(sum(o.capex[u] for u in users)) / 1e6,
                      "peak_mw": float(sum(o.peak_kw[u] for u in users)) / 1000,
                      "bore_km": float(sum(o.bore_m[u] for u in users)) / 1000}
    fuel = np.array([Pt.fuel_yen_per_mwh(sc.kerosene_yen_l) for sc in pl.scens])
    out["kerosene"] = {"yen_kwh": float(p @ fuel) / 1000, "by_scenario": (fuel / 1000).tolist()}
    return out


def run_case(inst, P, scens, s: al.Setting, published, extra, p, full_time: float = 0.0,
             full_gap: float | None = None) -> dict:
    t0 = time.perf_counter()
    start = al.start_from(published, inst, P, s)
    kept = al.solve_choice(inst, P, scens, s, edges=published.E, fix={**published.build(), "a": start.a},
                           design_peak=published.ud.peak)
    full = {"full_time": full_time, "full_rel_gap": full_gap}
    net_only = al.solve_choice_kernel(inst, P, scens, replace(s, options=()), extra_edges=extra, start=published,
                                      **full)
    both = al.solve_choice_kernel(inst, P, scens, s, extra_edges=extra, start=start, **full)
    own_total, own_choice = al.standalone_only(both.opts, p)
    users = published.connected
    return {
        "setting": {"tariff": s.tariff, "performance": s.performance, "options": list(s.options),
                    "energy_yen_kwh": s.params(P).power_yen_kwh, "basic_yen_kw_year": s.T.basic_yen_kw_year,
                    "air_eff": s.H.air_eff, "ground_eff": s.H.ground_eff},
        "network_only": describe(net_only),
        "options_only": {"expected_net_m": own_total / 1e6, "choice": own_choice,
                         "counts": {k: own_choice.count(k) for k in al.CHOICES}},
        "both": describe(both),
        "published_kept": describe(kept),
        "network_value_against_best_alternative_m": (both.expected_net - own_total) / 1e6,
        "theme1_users_heat_cost": heat_cost(kept, users),
        "per_user": al.per_user(both),
        "seconds": time.perf_counter() - t0,
    }


def m(v) -> str:
    return "–" if v is None else f"{v:,.1f}"


def tables(res: dict) -> str:
    """The tables of docs/heat-alternatives.md, in English and Japanese."""
    lines = []
    e0 = res["E0"]
    lines += ["## E0: theme 1 reproduced", "",
              "| | Net benefit (M yen/yr) | Sites | Pipe km |", "|---|---|---|---|",
              (f"| Published plan (network.seeded_plan) | {m(e0['published']['net_m'])} | {e0['published']['sites']} | "
              f"{e0['published']['km']:.1f} |"),
              f"| Theme 5 solver, options off | {m(e0['theme5']['net_m'])} | {e0['theme5']['sites']} | {e0['theme5']['km']:.1f} |",
              ""]
    lines += ["## E1: net benefit by case (M yen a year, expected)", "",
              ("| Tariff | Heat pumps | Network alone | Own heat pumps alone | Both | of which network | of which own | "
              "Network kept, others choose | Users N / A / G / K | Pipe km |"),
              "|---|---|---|---|---|---|---|---|---|---|"]
    for key, c in res["E1"].items():
        b, cnt = c["both"], c["both"]["counts"]
        lines.append(f"| {c['setting']['tariff']} | {c['setting']['performance']} | {m(c['network_only']['expected_net_m'])} | "
                     f"{m(c['options_only']['expected_net_m'])} | {m(b['expected_net_m'])} | {m(b['network_net_m'])} | "
                     f"{m(b['standalone_net_m'])} | {m(c['published_kept']['expected_net_m'])} | "
                     f"{cnt['network']} / {cnt['ashp']} / {cnt['gshp']} / {cnt['kerosene']} | {b['pipe_km']:.1f} |")
    lines += ["", "## E1: cost of heat for theme 1's users (yen per kWh of heat, expected)", "",
              "| Tariff | Heat pumps | Network | Own air source | Own ground source | Kerosene |", "|---|---|---|---|---|---|"]
    for key, c in res["E1"].items():
        h = c["theme1_users_heat_cost"]
        lines.append(f"| {c['setting']['tariff']} | {c['setting']['performance']} | {m(h['network']['yen_kwh'])} | "
                     f"{m(h['ashp']['yen_kwh'])} | {m(h['gshp']['yen_kwh'])} | {m(h['kerosene']['yen_kwh'])} |")
    lines += ["", "## E1 on today's facilities (assumed sites without demand)", "",
              "| Tariff | Heat pumps | Network alone | Own heat pumps alone | Both | Users N / A / G / K | Pipe km |",
              "|---|---|---|---|---|---|---|"]
    for key, c in res["today"].items():
        b, cnt = c["both"], c["both"]["counts"]
        lines.append(f"| {c['setting']['tariff']} | {c['setting']['performance']} | {m(c['network_only']['expected_net_m'])} | "
                     f"{m(c['options_only']['expected_net_m'])} | {m(b['expected_net_m'])} | "
                     f"{cnt['network']} / {cnt['ashp']} / {cnt['gshp']} / {cnt['kerosene']} | {b['pipe_km']:.1f} |")
    lines += ["", "## E1 with every heat pump sized below the design load (the rest on kerosene)", "",
              "| Case | Network alone | Own heat pumps alone | Both | Users N / A / G / K | Pipe km |", "|---|---|---|---|---|---|"]
    for key, c in res.get("sizing", {}).items():
        b, cnt = c["both"], c["both"]["counts"]
        lines.append(f"| {key} | {m(c['network_only']['expected_net_m'])} | {m(c['options_only']['expected_net_m'])} | "
                     f"{m(b['expected_net_m'])} | {cnt['network']} / {cnt['ashp']} / {cnt['gshp']} / {cnt['kerosene']} | "
                     f"{b['pipe_km']:.1f} |")
    main = res["E1"]["-".join(MAIN)]
    lines += ["", f"## Users in the main case ({MAIN[0]} tariff, {MAIN[1]} heat pumps)", "",
              ("| User | Kind | MWh/yr | Design MW | Takes | Own air source: saving (M yen/yr), seasonal COP | "
              "Own ground source: saving, COP, borehole km |"), "|---|---|---|---|---|---|---|"]
    for r in main["per_user"]:
        a, g = r["ashp"], r["gshp"]
        lines.append(f"| {r['name_en']} | {r['kind']} | {r['annual_mwh']:,.0f} | {r['design_mw']:.2f} | {r['choice']} | "
                     f"{a['saving_m']:.1f}, {m(a['seasonal_cop'])} | {g['saving_m']:.1f}, {m(g['seasonal_cop'])}, "
                     f"{g['bore_km']:.1f} |")
    return "\n".join(lines) + "\n"


def proof(c: dict) -> str:
    """The full MILP's gap for the network alone and for both, when it ran."""
    parts = []
    for k in ("network_only", "both"):
        kn = c[k].get("kernel") or {}
        if kn.get("full_gap") is not None:
            parts.append(f"{k} full gap {kn['full_gap']:.3%} in {kn['full_seconds']:.0f} s")
    return ("; " + ", ".join(parts)) if parts else ""


def solver_label(P: Params) -> str:
    """The solver the run used, for the provenance block: Params.solver or DCOPT_SOLVER (as the model
    code reads it), with gurobipy's version when it is Gurobi."""
    if solver_name(P) == "gurobi":
        import gurobipy as gp
        return "gurobi " + ".".join(str(v) for v in gp.gurobi.version())
    return P.solver or "highs (default)"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Theme 5: the network against each user's own heat pump.")
    ap.add_argument("--time-limit", type=float, default=60.0, help="seconds per MILP (theme 1 uses 60)")
    ap.add_argument("--full-time", type=float, default=0.0,
                    help="seconds for the full MILP on every candidate link after each kernel search of E1, "
                         "today and sizing, warm-started from its plan (0: off, as published)")
    ap.add_argument("--full-gap", type=float, default=1e-4,
                    help="relative gap for that full MILP (1e-4, as theme 1's proofs with Gurobi)")
    args = ap.parse_args(argv)
    use_overpass_mirror()
    t0 = time.perf_counter()
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    sakura, sites = ishikari_sites()
    inst = build_instance(ishikari_sources(sakura), sites)
    P, scens = Params(mode="ambient", time_limit=args.time_limit), default_scenarios()
    p = np.array([s.prob for s in scens])

    published, links = seeded_plan(inst, P, scens)
    again = al.solve_choice_kernel(inst, P, scens, al.Setting(tariff="theme1", options=()), extra_edges=links)
    res: dict = {"E0": {
        "published": {"net_m": published.expected_net / 1e6, "sites": len(published.connected),
                      "km": published.pipe_m / 1000, "connected": [inst.users[u].key for u in published.connected]},
        "theme5": {"net_m": again.expected_net / 1e6, "sites": len(again.plan.connected), "km": again.plan.pipe_m / 1000,
                   "same_build": bool(np.array_equal(again.plan.y, published.y) if again.plan.E == published.E
                                      else sorted(again.plan.built) == sorted(published.built))},
        "difference_m": (again.expected_net - published.expected_net) / 1e6}}
    print(f"E0: published {published.expected_net / 1e6:.2f}, theme 5 solver {again.expected_net / 1e6:.2f}", flush=True)
    extra = sorted(set(links) | {(a, b) for a, b, _, _ in published.built})

    full = (args.full_time, args.full_gap)
    res["E1"] = {}
    for tk in TARIFF_KEYS:
        for hk in PERF_KEYS:
            c = run_case(inst, P, scens, al.Setting(tariff=tk, performance=hk), published, extra, p, *full)
            res["E1"][f"{tk}-{hk}"] = c
            b = c["both"]
            print(f"E1 {tk}-{hk}: network alone {c['network_only']['expected_net_m']:.1f}, own alone "
                  f"{c['options_only']['expected_net_m']:.1f}, both {b['expected_net_m']:.1f} {b['counts']} "
                  f"({c['seconds']:.0f} s){proof(c)}", flush=True)

    inst_t = today(inst)
    published_t = al.solve_choice_kernel(inst_t, P, scens, al.Setting(tariff="theme1", options=()), extra_edges=links).plan
    extra_t = sorted(set(links) | {(a, b) for a, b, _, _ in published_t.built})
    res["today"] = {}
    for tk, hk in TODAY_CASES:
        c = run_case(inst_t, P, scens, al.Setting(tariff=tk, performance=hk), published_t, extra_t, p, *full)
        res["today"][f"{tk}-{hk}"] = c
        print(f"today {tk}-{hk}: network alone {c['network_only']['expected_net_m']:.1f}, both "
              f"{c['both']['expected_net_m']:.1f} {c['both']['counts']}{proof(c)}", flush=True)

    res["sizing"] = {}
    for (tk, hk), alpha in SIZING_CASES:
        c = run_case(inst, replace(P, alpha=alpha), scens, al.Setting(tariff=tk, performance=hk), published, extra, p,
                     *full)
        res["sizing"][f"{tk}-{hk}-alpha{alpha:g}"] = c
        print(f"sizing {tk}-{hk} alpha {alpha:g}: network alone {c['network_only']['expected_net_m']:.1f}, both "
              f"{c['both']['expected_net_m']:.1f} {c['both']['counts']}{proof(c)}", flush=True)

    res["inputs"] = {"tariffs": {k: vars(v) for k, v in al.TARIFFS.items()},
                     "performance": {k: vars(v) for k, v in al.PERFORMANCE.items()},
                     "setting_defaults": vars(al.Setting()), "cop_table": al.cop_table(P),
                     "scenarios": [{"key": s.key, "prob": s.prob, "kerosene_yen_l": s.kerosene_yen_l, "it": s.it_level}
                                   for s in scens], "time_limit": args.time_limit,
                     "full_time": args.full_time, "full_gap": args.full_gap}
    res["seconds"] = round(time.perf_counter() - t0)
    res["provenance"] = provenance.stamp(solver=solver_label(P))
    out = OUT / stamp
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(plain(res), indent=1, ensure_ascii=False), encoding="utf-8")
    (out / "tables.md").write_text(tables(plain(res)), encoding="utf-8")
    print(f"results -> {out} ({res['seconds']} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
