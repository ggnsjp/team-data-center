"""Warm Ishikari, model v3 step A: heat loss charged per built pipe instead of a flat share.

    uv run python experiments/heat_loss_model/run.py                       # both temperature modes
    uv run python experiments/heat_loss_model/run.py --modes ambient --time-limit 60
    uv run python experiments/heat_loss_model/run.py --solver gurobi       # needs gurobipy

For each temperature mode, on the published scenarios and with the published search
(network.seeded_plan):
  v2                    the regional plan with the flat loss share (the published convention)
  v2, counted per pipe  the same build, its losses counted per pipe (deliveries re-optimised, nothing rebuilt)
  v3                    the regional plan made again with losses per pipe (Params.loss_model='pipe')
  v3, counted flat      the v3 build counted with the flat share
and both builds once more with other published pipe data (insulation series 1; twin pipes). Each build is
counted both ways, so that a difference between the searches is not read as a difference between the
models: "best per pipe" is the better of the two builds counted per pipe.
Results: results/heat_loss_model/<UTC stamp>/summary.json and summary.md. Plans can move slightly with
the machine, the solver and the number of threads.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from dcopt.common.geo import use_overpass_mirror
from dcopt.heat.network import (Params, build_instance, default_scenarios, ishikari_sources, seeded_plan, solve,
                                solver_name)
from dcopt.heat.v1 import ishikari_sites

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results" / "heat_loss_model"
M = 1e6
VARIANTS = {"series 1": {"loss_series": 1}, "twin, series 2": {"loss_pipe_kind": "twin"}}


def summary(plan) -> dict:
    """loss_mwh: expected MWh a year lost by the pipes kept warm, each pipe counted once
    (loss_model='pipe'), or the flat share of the heat delivered (the flat model); loss_all_warm_mwh:
    the same if every built pipe were kept warm in every scenario."""
    p, P = plan.p, plan.P
    delivered = float(p @ plan.delivered)
    per_pipe = plan.loss_wt is not None
    loss = float(p @ plan.loss) if per_pipe else P.loss_energy * delivered
    return {
        "loss_model": P.loss_model, "sites": len(plan.connected),
        "connected": [plan.inst.users[u].key for u in plan.connected], "per_dc": plan.sites_per_dc(),
        "km": plan.pipe_m / 1000, "km_by_dn": {str(k): v for k, v in plan.km_by_dn().items()},
        "expected_net_m": plan.expected_net / M, "net_per_scenario_m": [float(v) / M for v in plan.net],
        "delivered_mwh": delivered, "loss_mwh": loss, "loss_share": loss / delivered if delivered else None,
        "loss_all_warm_mwh": float(plan.loss_net.sum()) if per_pipe else None,
        "loss_by_dc_mwh": ({src.key: float(p @ plan.loss_dc[d].sum(axis=0)) for d, src in enumerate(plan.inst.sources)}
                           if per_pipe else None),
        "loss_cost_m": float(p @ plan.loss_cost) / M, "electricity_mwh": float(p @ plan.electricity),
        "co2_t": float(p @ plan.co2), "capex_m": plan.capex / M,
        "gap": (plan.kernel or {}).get("gap"), "seconds": plan.seconds,
        # the build itself, enough to count it again: every built link with its size, and who serves whom
        "pipes": [[a, b, P.sizes[k].dn] for a, b, _, k in plan.built],
        "served_by": {plan.inst.users[u].key: plan.inst.sources[int(plan.assign[u])].key for u in plan.connected},
    }


def recount(plan, P: Params):
    """The plan's build kept; deliveries re-optimised under P (another loss model or pipe data)."""
    return solve(plan.inst, P, plan.scens, edges=plan.E, fix=plan.build())


def table(res: dict) -> str:
    lines = ["# Heat loss per pipe (model v3, step A)", "",
             f"Solver {res['solver']}, {res['time_limit']:.0f} s per MILP, scenarios {', '.join(res['scenarios'])}, "
             f"commit {res['commit']}.", ""]
    for mode, r in res["modes"].items():
        lines += [f"## {mode}", "",
                  "| Build | Counted | Sites | km | Net benefit (M yen/yr) | Loss (MWh/yr) | Share of the heat delivered | "
                  "Cost of the loss (M yen/yr) | CO2 avoided (t/yr) | Gap |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        rows = [("v2", "flat share", r["v2"]), ("v2", "per pipe", r["v2, counted per pipe"]),
                ("v3", "per pipe", r["v3"]), ("v3", "flat share", r["v3, counted flat"])]
        rows += [("v2", f"per pipe, {k}", v) for k, v in r["v2 with other pipes"].items()]
        rows += [("v3", f"per pipe, {k}", v) for k, v in r["v3 with other pipes"].items()]
        for build, counted, s in rows:
            gap = "" if s["gap"] is None else f"{100 * s['gap']:.1f} %"
            lines.append(f"| {build} | {counted} | {s['sites']} | {s['km']:.1f} | {s['expected_net_m']:.1f} | "
                         f"{s['loss_mwh']:,.0f} | {100 * (s['loss_share'] or 0):.1f} % | "
                         f"{s['loss_cost_m']:.2f} | {s['co2_t']:,.0f} | {gap} |")
        best = r["best per pipe"]
        lines += ["", f"Best build counted per pipe: {best['build']} ({best['expected_net_m']:.1f} M yen/yr).", ""]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Model v3, step A: heat loss per built pipe.")
    ap.add_argument("--modes", default="ambient,central")
    ap.add_argument("--time-limit", type=float, default=60.0, help="seconds per MILP (theme 1 uses 60)")
    ap.add_argument("--solver", default=None, help="highs (default) or gurobi")
    args = ap.parse_args(argv)
    use_overpass_mirror()
    t0 = time.perf_counter()
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    sakura, sites = ishikari_sites()
    inst = build_instance(ishikari_sources(sakura), sites)
    scens = default_scenarios()
    base = Params(time_limit=args.time_limit, solver=args.solver)
    res: dict = {"solver": solver_name(base), "time_limit": args.time_limit, "scenarios": [s.key for s in scens],
                 "commit": commit, "modes": {}}
    for mode in args.modes.split(","):
        flat = replace(base, mode=mode)
        pipe = replace(flat, loss_model="pipe")
        v2, _ = seeded_plan(inst, flat, scens)
        print(f"{mode} v2: {v2.expected_net / M:.2f} M yen, {len(v2.connected)} sites, {v2.pipe_m / 1000:.1f} km", flush=True)
        v2p = recount(v2, pipe)
        v3, _ = seeded_plan(inst, pipe, scens)
        print(f"{mode} v3: {v3.expected_net / M:.2f} M yen, {len(v3.connected)} sites, {v3.pipe_m / 1000:.1f} km", flush=True)
        v3f = recount(v3, flat)
        best = max((v2p, "v2"), (v3, "v3"), key=lambda c: c[0].expected_net)
        res["modes"][mode] = {
            "v2": summary(v2), "v2, counted per pipe": summary(v2p), "v3": summary(v3), "v3, counted flat": summary(v3f),
            "v2 with other pipes": {k: summary(recount(v2, replace(pipe, **kw))) for k, kw in VARIANTS.items()},
            "v3 with other pipes": {k: summary(recount(v3, replace(pipe, **kw))) for k, kw in VARIANTS.items()},
            "best per pipe": {"build": best[1], "expected_net_m": best[0].expected_net / M},
        }
    res["seconds"] = time.perf_counter() - t0
    out = OUT / stamp
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    md = table(res)
    (out / "summary.md").write_text(md, encoding="utf-8")
    print(md)
    print(f"written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
