"""Warm Ishikari, model v3 step C: the waste heat hour by hour.

    uv run python experiments/heat_waste_hours/run.py                       # both temperature modes
    uv run python experiments/heat_waste_hours/run.py --modes central --time-limit 60
    uv run python experiments/heat_waste_hours/run.py --solver gurobi       # needs gurobipy

Steps A and B balance each data center's waste heat by the month. Step C also holds it hour by hour
(Params.waste_balance='hourly'): in each scenario every user gets a share of its peak from the network
and its own boiler covers the rest; the shares of the users that draw in the same hour fit in the heat
the data center gives off; a user gets from the network what its hourly load capped at its share adds
up to. For each temperature mode, on the published scenarios and with the published search
(network.seeded_plan):
  B                 step B's plan: sized on design hours, waste heat balanced by the month
  C                 made again with the waste heat hour by hour
  C, whole peaks    made again with every connected user at its whole peak in every scenario in which
                    its data center runs (Params.firm_peak): no boiler at the peak
  A + B + C         C with the heat loss charged per built pipe (step A)
Every build is counted under each of these rules, and under A + B, with its pipes and connections kept
and the deliveries, the shares and the central heat pump re-optimised. A difference between two searches
is then not read as a difference between two rules, and the table gives the best build for each rule. A
build does not fit "C, whole peaks" when a data center gives off less than its users' whole peaks draw.
Two more searches only add builds to count: B and C with one larger pipe on the list, the search that
found step B's best ambient build (the experiment of step B).
Results: results/heat_waste_hours/<UTC stamp>/summary.json and summary.md. Plans can move slightly
with the machine, the solver and the number of threads.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path


from dcopt.common import provenance
from dcopt.common.geo import use_overpass_mirror
from dcopt.heat.network import (HOURS, Params, build_instance, default_scenarios, design_hour_draw, ishikari_sources,
                                seeded_plan, solver_name)
from dcopt.heat.v1 import ishikari_sites

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "heat_waste_hours"
M = 1e6
SEARCHED = ("B", "C", "C, whole peaks", "A + B + C")           # the plans made by a search
RULES = ("B", "C", "C, whole peaks", "A + B", "A + B + C")     # the rules every build is counted under
EXTRA_BUILDS = {"B, with a DN300 pipe": "B", "C, with a DN300 pipe": "C"}   # more builds to count: the rule searched

# the step B experiment's helpers (how a plan is saved, and how a build is counted under another rule)
_spec = importlib.util.spec_from_file_location("heat_design_hours_run", ROOT / "experiments" / "heat_design_hours" / "run.py")
step_b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(step_b)


def plan_params(base: Params, mode: str) -> dict[str, Params]:
    """The Params of every rule of the experiment, by its name in the tables."""
    b = replace(base, mode=mode, sizing="hourly")
    c = replace(b, waste_balance="hourly")
    return {"B": b, "C": c, "C, whole peaks": replace(c, firm_peak=True),
            "A + B": replace(b, loss_model="pipe"), "A + B + C": replace(c, loss_model="pipe")}


def shares(plan) -> dict | None:
    """For a plan made or counted with the waste heat hour by hour: per data center with users and per
    scenario, the MW of waste heat it gives off, the MW its users draw in the hour of full draw with their
    shares, and the part of the users' peaks that the shares cover; and the MW the users' whole peaks
    would draw."""
    if plan.allot is None:
        return None
    ud, P = plan.ud, plan.P
    c = P.alpha * ud.peak
    drawn = design_hour_draw(plan).max(axis=2)                           # D x W
    given = plan.W[:, 0, :] / HOURS[0]                                    # D x W
    out = {}
    for d, src in enumerate(plan.inst.sources):
        mine = [u for u in plan.connected if plan.assign[u] == d]
        if not mine:
            continue
        whole = max(float(sum(ud.rho[u] * ud.on[p, ud.cls[u]] * c[u] for u in mine)) for p in range(ud.on.shape[0]))
        out[src.key] = {"gives_off_mw": [float(v) for v in given[d]], "drawn_mw": [float(v) for v in drawn[d]],
                        "whole_peaks_draw_mw": whole,
                        "peaks_covered": [float(plan.allot[mine, w].sum() / c[mine].sum()) for w in range(len(plan.scens))]}
    return out


def summary(plan) -> dict:
    out = step_b.summary(plan)
    out["waste_balance"], out["firm_peak"] = plan.P.waste_balance, plan.P.firm_peak
    out["delivered_per_scenario_mwh"] = [float(v) for v in plan.delivered]
    out["shares"] = shares(plan)
    if plan.allot is not None:
        c = plan.P.alpha * plan.ud.peak
        out["user_shares"] = {plan.inst.users[u].key: [float(plan.allot[u, w] / c[u]) for w in range(len(plan.scens))]
                              for u in plan.connected}
        out["peaks_covered"] = [float(plan.allot[plan.connected, w].sum() / c[plan.connected].sum())
                                if plan.connected else None for w in range(len(plan.scens))]
    return out


def best_of(r: dict, rule: str) -> dict:
    """The summary of the best build counted as `rule`."""
    return r["counted"][f"{r['best'][rule]['build']} counted as {rule}"]


def pct(x) -> str:
    return "" if x is None else f"{100 * x:.0f} %"


def table(res: dict) -> str:
    keys = res["scenarios"]
    lines = ["# The waste heat hour by hour (model v3, step C)", "",
             f"Solver {res['provenance']['solver']}, {res['time_limit']:.0f} s per MILP, {res.get('seconds', 0):.0f} s in all, "
             f"scenarios {', '.join(keys)}, commit {res['commit']}"
             + (" with uncommitted changes" if res["provenance"]["uncommitted_changes"] else "")
             + f", data {res['provenance']['data_fingerprint']}.", ""]
    for mode, r in res["modes"].items():
        lines += [f"## {mode}", "",
                  "| Build | Counted as | Sites | km | Net benefit (M yen/yr) | Heat delivered (MWh/yr) | "
                  f"Part of the peaks covered ({' / '.join(keys)}) | Gap |", "|---|---|---|---|---|---|---|---|"]
        for key, s in r["counted"].items():
            build, rule = key.split(" counted as ")
            gap = "" if s["gap"] is None or build != rule else f"{100 * s['gap']:.1f} %"
            cover = " / ".join(pct(v) for v in s["peaks_covered"]) if s.get("peaks_covered") else ""
            lines.append(f"| {build} | {rule} | {s['sites']} | {s['km']:.1f} | {s['expected_net_m']:.2f} | "
                         f"{s['delivered_mwh']:,.0f} | {cover} | {gap} |")
        lines.append("")
        for rule, b in r["best"].items():
            lines.append(f"- Best build counted as {rule}: {b['build']} ({b['expected_net_m']:.2f} M yen/yr).")
        for name in r["does not fit"]:
            lines.append(f"- Does not fit: {name}.")
        for rule in RULES[1:]:
            if rule in r["best"] and "B" in r["best"]:
                was, now = set(best_of(r, "B")["connected"]), set(best_of(r, rule)["connected"])
                lines.append(f"- Best build counted as {rule}, against the best counted as B: leaves "
                             f"{', '.join(sorted(was - now)) or 'none'}; joins {', '.join(sorted(now - was)) or 'none'}.")
        for rule in ("C", "A + B + C"):
            if rule not in r["best"]:
                continue
            s = best_of(r, rule)
            lines += ["", f"Best build counted as {rule}, by data center ({' / '.join(keys)}):", "",
                      "| Data center | Gives off (MW) | Its users' whole peaks draw (MW) | Drawn with the shares (MW) | "
                      "Part of the peaks covered |", "|---|---|---|---|---|"]
            for dc, v in s["shares"].items():
                lines.append(f"| {dc} | {' / '.join(f'{x:.2f}' for x in v['gives_off_mw'])} | {v['whole_peaks_draw_mw']:.2f} | "
                             f"{' / '.join(f'{x:.2f}' for x in v['drawn_mw'])} | {' / '.join(pct(x) for x in v['peaks_covered'])} |")
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Model v3, step C: the waste heat hour by hour.")
    ap.add_argument("--modes", default="ambient,central")
    ap.add_argument("--time-limit", type=float, default=60.0, help="seconds per MILP (theme 1 uses 60)")
    ap.add_argument("--solver", default=None, help="highs (default) or gurobi")
    ap.add_argument("--no-pipe-loss", action="store_true", help="skip the A + B + C plan and the rules with step A's losses")
    args = ap.parse_args(argv)
    use_overpass_mirror()
    t0 = time.perf_counter()
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    sakura, sites = ishikari_sites()
    inst = build_instance(ishikari_sources(sakura), sites)
    scens = default_scenarios()
    base = Params(time_limit=args.time_limit, solver=args.solver)
    res: dict = {"solver": solver_name(base), "time_limit": args.time_limit, "scenarios": [x.key for x in scens],
                 "commit": commit, "modes": {}, "provenance": provenance.stamp(solver=step_b.solver_version(base))}
    for mode in args.modes.split(","):
        rules = {k: P for k, P in plan_params(base, mode).items() if not (args.no_pipe_loss and P.loss_model == "pipe")}
        built = {}
        for name in SEARCHED:
            if name not in rules:
                continue
            try:
                built[name], _ = seeded_plan(inst, rules[name], scens)
            except RuntimeError as e:
                if name in ("B", "C"):
                    raise
                # no plan within the time limit (the larger model of step A with HiGHS), or none exists
                print(f"{mode} {name}: no plan ({e})", flush=True)
                continue
            print(f"{mode} {name}: {built[name].expected_net / M:.2f} M yen, {len(built[name].connected)} sites, "
                  f"{built[name].pipe_m / 1000:.1f} km ({time.perf_counter() - t0:.0f} s)", flush=True)
        for name, rule in EXTRA_BUILDS.items():
            wider = replace(rules[rule], sizes=(*rules[rule].sizes, step_b.SENSITIVITY_PIPE))
            built[name], _ = seeded_plan(inst, wider, scens)
            print(f"{mode} {name}: {built[name].expected_net / M:.2f} M yen, {len(built[name].connected)} sites, "
                  f"{built[name].pipe_m / 1000:.1f} km ({time.perf_counter() - t0:.0f} s)", flush=True)
        r: dict = {"built": list(built), "counted": {}, "best": {}, "does not fit": []}
        for rule, P in rules.items():
            plans = {}
            for build, plan in built.items():
                again = plan if build == rule else step_b.recount(plan, P)
                if again is None:
                    r["does not fit"].append(f"{build} counted as {rule}")
                    continue
                plans[build] = again
                r["counted"][f"{build} counted as {rule}"] = summary(again)
            if plans:
                best = max(plans, key=lambda k: plans[k].expected_net)
                r["best"][rule] = {"build": best, "expected_net_m": plans[best].expected_net / M}
                print(f"{mode} best build counted as {rule}: {best} ({plans[best].expected_net / M:.2f} M yen)", flush=True)
        res["modes"][mode] = r
    res["seconds"] = time.perf_counter() - t0
    out = OUT / stamp
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=step_b._jsonable), encoding="utf-8")
    md = table(res)
    (out / "summary.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
