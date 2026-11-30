"""Warm Ishikari, model v3 step A: heat loss charged per built pipe instead of a flat share.

    uv run python experiments/heat_loss_model/run.py                       # both temperature modes
    uv run python experiments/heat_loss_model/run.py --modes ambient --time-limit 60
    uv run python experiments/heat_loss_model/run.py --solver gurobi       # needs gurobipy

For each temperature mode, on the published scenarios and with the published search
(network.seeded_plan):
  v2                    the regional plan with the flat loss share (the published convention)
  v2, counted per pipe  the same build, its losses counted per pipe (deliveries re-optimised, nothing rebuilt)
  v3                    the regional plan made again with losses per pipe (Params.loss_model='pipe')
and both builds once more with other published pipe data (insulation series 1; twin pipes).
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
    p, P = plan.p, plan.P
    delivered = float(p @ plan.delivered)
    per_pipe = plan.loss_dc is not None
    loss = float(p @ plan.loss) if per_pipe else P.loss_energy * delivered
    return {
        "loss_model": P.loss_model, "sites": len(plan.connected),
        "connected": [plan.inst.users[u].key for u in plan.connected], "per_dc": plan.sites_per_dc(),
        "km": plan.pipe_m / 1000, "km_by_dn": {str(k): v for k, v in plan.km_by_dn().items()},
        "expected_net_m": plan.expected_net / M, "net_per_scenario_m": [float(v) / M for v in plan.net],
        "delivered_mwh": delivered, "loss_mwh": loss, "loss_share": loss / delivered if delivered else None,
        "loss_by_dc_mwh": ({src.key: float(plan.loss_dc[d].sum()) for d, src in enumerate(plan.inst.sources)}
                           if per_pipe else None),
        "loss_cost_m": float(p @ plan.loss_cost) / M, "electricity_mwh": float(p @ plan.electricity),
        "co2_t": float(p @ plan.co2), "capex_m": plan.capex / M,
        "gap": (plan.kernel or {}).get("gap"), "seconds": plan.seconds,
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
                  "| Plan | Sites | km | Net benefit (M yen/yr) | Loss (MWh/yr) | Share of the heat delivered | "
                  "Cost of the loss (M yen/yr) | CO2 avoided (t/yr) | Gap |", "|---|---|---|---|---|---|---|---|---|"]
        rows = [(k, r[k]) for k in ("v2", "v2, counted per pipe", "v3")]
        rows += [(f"v2, {k}", v) for k, v in r["v2 with other pipes"].items()]
        rows += [(f"v3, {k}", v) for k, v in r["v3 with other pipes"].items()]
        for name, s in rows:
            gap = "" if s["gap"] is None else f"{100 * s['gap']:.1f} %"
            lines.append(f"| {name} | {s['sites']} | {s['km']:.1f} | {s['expected_net_m']:.1f} | {s['loss_mwh']:,.0f} | "
                         f"{100 * (s['loss_share'] or 0):.1f} % | {s['loss_cost_m']:.2f} | {s['co2_t']:,.0f} | {gap} |")
        lines.append("")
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
        res["modes"][mode] = {
            "v2": summary(v2), "v2, counted per pipe": summary(v2p), "v3": summary(v3),
            "v2 with other pipes": {k: summary(recount(v2, replace(pipe, **kw))) for k, kw in VARIANTS.items()},
            "v3 with other pipes": {k: summary(recount(v3, replace(pipe, **kw))) for k, kw in VARIANTS.items()},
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
