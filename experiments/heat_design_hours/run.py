"""Warm Ishikari, model v3 step B: pipes and the central heat pump sized on design hours.

    uv run python experiments/heat_design_hours/run.py                       # both temperature modes
    uv run python experiments/heat_design_hours/run.py --modes central --time-limit 60
    uv run python experiments/heat_design_hours/run.py --solver gurobi       # needs gurobipy

For each temperature mode, on the published scenarios and with the published search
(network.seeded_plan):
  v2                  the regional plan sized for the sum of the users' peaks (the published convention)
  B, own peaks        sized for the sum of the users' hourly peaks (sizing='hourly', coincidence off):
                      what the new peaks alone change
  B                   sized for the users' load together in the design hours (sizing='hourly')
  A + B               B with the heat loss charged per built pipe (step A)
and, link by link, what the pipes of the v2 plan would have to carry in the design hours. The three B
builds are also counted under each other's rules (pipes and connections kept, deliveries and the central
heat pump re-optimised), so that a difference between two searches is not read as a difference between
two models: a build made for the sum of the peaks stays feasible when the hours are counted together.
The builds of the two road-heating plans below are counted as B and as A + B as well, when they fit.
Two more plans show how far B rests on the road heating, the one large user whose peak B nearly doubles:
  B, road heating at v2's peak   B with the road heating left on v2's peak factor
  B, with a DN300 pipe           B with one larger pipe on the list (SENSITIVITY_PIPE)
Results: results/heat_design_hours/<UTC stamp>/summary.json and summary.md. Plans can move slightly
with the machine, the solver and the number of threads. check.py, next to this file, counts every plan
of a results file again from its saved pipes and connections.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from dcopt.common import provenance
from dcopt.common.geo import use_overpass_mirror
from dcopt.heat import design
from dcopt.heat.network import (Params, PipeSize, build_instance, default_scenarios, ishikari_sources,
                                link_design_loads, pipe_cost_yen_m, seeded_plan, solve, solver_name, user_data)
from dcopt.heat.v1 import ishikari_sites

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "heat_design_hours"
M = 1e6
PLANS = ("v2", "B, own peaks", "B", "A + B")
# One size above the list, for the sensitivity only: JIS G 3452 300A (inner diameter 304.7 mm), 2.4 m/s
# (the list's velocities continued: 2.0 at DN200, 2.2 at DN250) and the list's cost line, which is
# read off quotes for 25A to 250A and is extended here beyond them.
SENSITIVITY_PIPE = PipeSize(300, 0.3047, 2.4, pipe_cost_yen_m(300))
SENSITIVITIES = {
    "B, road heating at v2's peak": lambda P: replace(P, profile_class={**design.CLASS_OF_KIND, "snow": design.FLAT}),
    "B, with a DN300 pipe": lambda P: replace(P, sizes=(*P.sizes, SENSITIVITY_PIPE)),
}


def plan_params(base: Params, mode: str, pipe_loss: bool = True, sensitivities: bool = True) -> dict[str, Params]:
    """The Params of every plan of the experiment, by its name in the tables."""
    v2 = replace(base, mode=mode)
    hp = replace(v2, sizing="hourly")
    plans = {"v2": v2, "B, own peaks": replace(hp, coincidence=False), "B": hp}
    if pipe_loss:
        plans["A + B"] = replace(hp, loss_model="pipe")
    if sensitivities:
        plans.update({name: f(hp) for name, f in SENSITIVITIES.items()})
    return plans


def solver_version(P: Params) -> str:
    """The solver's name and version, for the stamp saved with the results."""
    if solver_name(P) == "gurobi":
        import gurobipy as gp
        return "gurobi " + ".".join(str(v) for v in gp.gurobi.version())
    from importlib.metadata import version
    return f"highs {version('highspy')}"


def summary(plan) -> dict:
    p = plan.p
    out = {
        "sizing": plan.P.sizing, "coincidence": plan.P.coincidence, "loss_model": plan.P.loss_model,
        "sites": len(plan.connected), "connected": [plan.inst.users[u].key for u in plan.connected],
        "per_dc": plan.sites_per_dc(), "km": plan.pipe_m / 1000,
        "km_by_dn": {str(k): v for k, v in plan.km_by_dn().items()},
        "expected_net_m": plan.expected_net / M, "net_per_scenario_m": [float(v) / M for v in plan.net],
        "delivered_mwh": float(p @ plan.delivered), "capex_m": plan.capex / M, "capex_pipes_m": plan.capex_pipes / M,
        "capex_hp_m": plan.capex_hp / M, "co2_t": float(p @ plan.co2),
        "hp_central_mw": None if plan.hp_central_mw is None else [float(v) for v in plan.hp_central_mw],
        "peak_sum_mw": float(plan.P.alpha * plan.ud.peak[plan.connected].sum()),
        "gap": (plan.kernel or {}).get("gap"), "seconds": plan.seconds, "design_hour_waste": design_hour_waste(plan),
        # the build itself, enough to count it again: every built link with its size, and who serves whom
        "pipes": [[a, b, plan.P.sizes[k].dn] for a, b, _, k in plan.built],
        "served_by": {plan.inst.users[u].key: plan.inst.sources[int(plan.assign[u])].key for u in plan.connected},
    }
    if plan.ud.psi is not None:
        links = link_design_loads(plan)
        out["links"] = links
        out["trunk_ratio"] = (sum(r["coincident_mw"] * r["m"] for r in links)
                              / max(sum(r["sum_of_peaks_mw"] * r["m"] for r in links), 1e-9))
    return out


def design_hour_waste(plan) -> dict:
    """Per data center with users: the MW of waste heat its users draw in their worst design hour
    (for a plan sized the published way: with every user at its peak), against the MW the data center
    gives off in the scenarios (IT load x recoverable share). The model balances waste heat by the
    month only, so this is a check on the plan, not a row of the model."""
    ud, P = plan.ud, plan.P
    c = P.alpha * ud.peak
    out = {}
    for d, src in enumerate(plan.inst.sources):
        mine = [u for u in plan.connected if plan.assign[u] == d]
        if not mine:
            continue
        if ud.psi is not None:
            draw = max(float(sum(ud.r[u] * ud.psi[r, ud.cls[u]] * c[u] for u in mine)) for r in range(ud.psi.shape[0]))
        else:
            draw = float(sum(ud.r[u] * c[u] for u in mine))
        heat = sorted({float(s.it_load(src) * P.recovery) for s in plan.scens})
        out[src.key] = {"draw_mw": draw, "gives_off_mw": [heat[0], heat[-1]]}
    return out


def recount(plan, P: Params):
    """The plan's build kept; deliveries (and the central heat pump) re-optimised under P. None when
    the build does not fit P: a pipe too small for P's loads. A size that P's list does not have is
    taken as P's largest (the build then fits only if that size carries the link's load)."""
    fix = plan.build()
    K = len(P.sizes)
    if fix["y"].shape[1] != K:
        y = np.zeros((fix["y"].shape[0], K))
        for e, row in enumerate(fix["y"]):
            if row.max() > 0.5:
                y[e, min(int(np.argmax(row)), K - 1)] = 1.0
        fix["y"] = y
    try:
        return solve(plan.inst, P, plan.scens, edges=plan.E, fix=fix)
    except RuntimeError:
        return None


def recount_links(plan, ud) -> dict:
    """The plan's built links against the loads of the design hours (ud from sizing='hourly'): how many
    are smaller than those loads need, and how many could be smaller."""
    rows = [r for r in link_design_loads(plan, ud) if r["m"] >= 1.0]      # a link between two users at one
    dns = [s.dn for s in plan.P.sizes]                                    # address costs nothing at any size
    short = [r for r in rows if r["coincident_mw"] > r["cap_mw"] + 1e-9]
    over = [r for r in rows if r["smallest_dn"] is not None and r["smallest_dn"] < r["dn"]]
    return {"links": len(rows), "too_small": len(short), "too_small_km": sum(r["m"] for r in short) / 1000,
            "could_be_smaller": len(over), "could_be_smaller_km": sum(r["m"] for r in over) / 1000,
            "steps_smaller": sum(dns.index(r["dn"]) - dns.index(r["smallest_dn"]) for r in over),
            "rows": rows}


def best_of(r: dict, rule: str) -> dict:
    """The summary of the best build counted as `rule` (the rule's own search, or another build counted again)."""
    build = r.get("best", {}).get(rule, {}).get("build", rule)
    return r[rule] if build == rule else r["recounts"][f"{build} counted as {rule}"]


def table(res: dict) -> str:
    d = res["design"]
    lines = ["# Design-hour sizing (model v3, step B)", "",
             f"Solver {res['provenance']['solver']}, {res['time_limit']:.0f} s per MILP, {res.get('seconds', 0):.0f} s in all, scenarios {', '.join(res['scenarios'])}, "
             f"commit {res['commit']}" + (" with uncommitted changes" if res["provenance"]["uncommitted_changes"] else "")
             + f", data {res['provenance']['data_fingerprint']}.", "",
             f"Hourly weather {d['years'][0]}-{d['years'][1]} (JMA, Sapporo; January-March and November-December): "
             f"{d['hours']:,} hours, coldest {d['coldest']:.1f} C, design temperature {d['design_t']:.1f} C "
             f"(99.6 % annual value). Upper hull: {d['n_hull']} hours. Road heating runs {d['melt_hours']:,.0f} hours "
             "a year by its rule.", "",
             "## Design load per MWh a year of demand", "",
             "| Kind | Class | v2 (MW per GWh/yr) | B (MW per GWh/yr) | B / v2 | Full-load hours (B) |", "|---|---|---|---|---|---|"]
    for kind, k in d["kinds"].items():
        lines.append(f"| {kind} | {k['class']} | {k['v2_mw_per_gwh']:.3f} | {k['v3_mw_per_gwh']:.3f} | "
                     f"{k['v3_mw_per_gwh'] / k['v2_mw_per_gwh']:.2f} | {k['full_load_h']:,.0f} |")
    for mode, r in res["modes"].items():
        lines += ["", f"## {mode}", "",
                  "| Build | Counted as | Sites | km | Net benefit (M yen/yr) | Pipes (M yen) | Heat pumps (M yen) | "
                  "Central heat pump (MW) | Sum of the users' peaks (MW) | Gap |", "|---|---|---|---|---|---|---|---|---|---|"]
        rows = [(name, name, r.get(name)) for name in PLANS]
        rows += [(build, rule, s) for (build, rule), s in ((tuple(k.split(" counted as ")), v)
                                                           for k, v in r.get("recounts", {}).items())]
        rows += [(name, name, r.get(name)) for name in SENSITIVITIES]
        for build, rule, s in rows:
            if s is None:
                continue
            gap = "" if s["gap"] is None else f"{100 * s['gap']:.1f} %"
            hp = "" if s["hp_central_mw"] is None else f"{sum(s['hp_central_mw']):.2f}"
            lines.append(f"| {build} | {rule} | {s['sites']} | {s['km']:.1f} | {s['expected_net_m']:.2f} | "
                         f"{s['capex_pipes_m']:,.0f} | {s['capex_hp_m']:,.0f} | {hp} | {s['peak_sum_mw']:.2f} | {gap} |")
        lines.append("")
        for rule, b in r.get("best", {}).items():
            lines.append(f"- Best build counted as {rule}: {b['build']} ({b['expected_net_m']:.2f} M yen/yr).")
        for name in (*PLANS[1:], *SENSITIVITIES):
            if name in r:
                was, now = set(r["v2"]["connected"]), set(r[name]["connected"])
                lines.append(f"- {name}, against v2: leaves {', '.join(sorted(was - now)) or 'none'}; "
                             f"joins {', '.join(sorted(now - was)) or 'none'}.")
        for name in ("v2", "B"):         # (with losses per pipe the users' draw leaves the pipes' loss out)
            if name in r:
                lines.append(f"- Waste heat in the worst design hour, {name}: " + "; ".join(
                    f"{k} draws {v['draw_mw']:.1f} MW and gives off {v['gives_off_mw'][0]:.1f} to {v['gives_off_mw'][1]:.1f} MW"
                    for k, v in best_of(r, name)["design_hour_waste"].items()) + " (not a row of the model).")
        no_pipe = r.get("no pipe carries")
        if no_pipe:
            lines.append("- Peak above the largest pipe of the list: "
                         + "; ".join(f"{k} ({', '.join(v) or 'none'})" for k, v in no_pipe.items()) + ".")
        rc = r["v2 links in the design hours"]
        lines += ["", f"The v2 plan's {rc['links']} links in the design hours: {rc['too_small']} too small "
                      f"({rc['too_small_km']:.1f} km), {rc['could_be_smaller']} could be smaller "
                      f"({rc['could_be_smaller_km']:.1f} km, {rc['steps_smaller']} size steps in all).",
                  f"B's pipes carry {100 * best_of(r, 'B')['trunk_ratio']:.0f} % of the sum of their users' peaks "
                  "(weighted by length)."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Model v3, step B: design-hour sizing.")
    ap.add_argument("--modes", default="ambient,central")
    ap.add_argument("--time-limit", type=float, default=60.0, help="seconds per MILP (theme 1 uses 60)")
    ap.add_argument("--solver", default=None, help="highs (default) or gurobi")
    ap.add_argument("--no-pipe-loss", action="store_true", help="skip the A + B plan")
    ap.add_argument("--no-sensitivities", action="store_true", help="skip the two road-heating plans")
    args = ap.parse_args(argv)
    use_overpass_mirror()
    t0 = time.perf_counter()
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    sakura, sites = ishikari_sites()
    inst = build_instance(ishikari_sources(sakura), sites)
    scens = default_scenarios()
    base = Params(time_limit=args.time_limit, solver=args.solver)
    s = design.summary()
    res: dict = {"solver": solver_name(base), "time_limit": args.time_limit, "scenarios": [x.key for x in scens],
                 "commit": commit, "modes": {}, "provenance": provenance.stamp(solver=solver_version(base)),
                 "design": {k: s[k] for k in ("years", "hours", "filled_t", "design_t", "coldest", "kinds", "n_hull",
                                              "melt_hours")}}
    for mode in args.modes.split(","):
        plans = plan_params(base, mode, not args.no_pipe_loss, not args.no_sensitivities)
        hp = plans["B"]
        r: dict = {}
        built = {}
        for name, P in plans.items():
            try:
                plan, _ = seeded_plan(inst, P, scens)
            except RuntimeError as e:
                if name in ("v2", "B"):
                    raise
                # the larger model of step A can end a short time limit without a plan (HiGHS, 60 s)
                print(f"{mode} {name}: no plan within the time limit ({e})", flush=True)
                continue
            built[name] = plan
            r[name] = summary(plan)
            print(f"{mode} {name}: {plan.expected_net / M:.2f} M yen, {len(plan.connected)} sites, "
                  f"{plan.pipe_m / 1000:.1f} km ({time.perf_counter() - t0:.0f} s)", flush=True)
        rules = {name: plans[name] for name in ("B, own peaks", "B", "A + B") if name in built}
        r["recounts"], r["best"] = {}, {}
        for rule, P in rules.items():
            counted = {rule: built[rule]}
            for build in ("B, own peaks", "B", "A + B", *SENSITIVITIES):
                again = recount(built[build], P) if build in built and build != rule else None
                if again is not None:
                    counted[build] = again
                    r["recounts"][f"{build} counted as {rule}"] = summary(again)
            best = max(counted, key=lambda k: counted[k].expected_net)
            r["best"][rule] = {"build": best, "expected_net_m": counted[best].expected_net / M}
            print(f"{mode} best build counted as {rule}: {best} ({counted[best].expected_net / M:.2f} M yen)", flush=True)
        ud = user_data(inst, hp, scens)
        r["v2 links in the design hours"] = recount_links(built["v2"], ud)
        cap = max(sz.capacity_mw(hp.dT) for sz in hp.sizes)
        r["no pipe carries"] = {"v2": [inst.users[u].key for u in range(inst.U) if built["v2"].ud.q[u] > cap + 1e-9],
                                "B": [inst.users[u].key for u in range(inst.U) if ud.q[u] > cap + 1e-9]}
        r["design rows"] = [{"hours": list(h), "psi": dict(zip(list(ud.design.classes) + ["flat"], map(float, p)))}
                            for h, p in zip(ud.design.rows, ud.psi)]
        r["peaks_mw"] = {inst.users[u].key: {"v2": float(built["v2"].ud.peak[u]), "B": float(ud.peak[u])}
                         for u in sorted(set(built["v2"].connected) | set(built["B"].connected))}
        res["modes"][mode] = r
    res["seconds"] = time.perf_counter() - t0
    out = OUT / stamp
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=_jsonable), encoding="utf-8")
    md = table(res)
    (out / "summary.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"written to {out}")
    return 0


def _jsonable(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (tuple, np.ndarray)):
        return list(o)
    raise TypeError(type(o))


if __name__ == "__main__":
    raise SystemExit(main())
