"""Checks on a finished run of experiments/heat_design_hours/run.py.

    uv run python experiments/heat_design_hours/check.py                 # the latest run
    uv run python experiments/heat_design_hours/check.py results/heat_design_hours/<stamp>/summary.json

For every plan of the results file, and for the best build of each rule:
  1. counted again from its saved pipes and connections, the plan gives the value in the file;
  2. every built link carries its load in the design hours;
  3. with losses per pipe (step A), the value is the same when each data center may make up losses
     only on links that its own users use. Step A's rows let any running data center make up the loss
     of a link that is kept warm; this shows that the plans here do not rest on that.
Exit status 1 when a check fails.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from dcopt.common.geo import use_overpass_mirror
from dcopt.heat import network as net
from dcopt.heat.network import Params, build_instance, default_scenarios, ishikari_sources, link_design_loads, solve
from dcopt.heat.v1 import ishikari_sites

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import OUT, plan_params  # noqa: E402

M = 1e6


def saved_build(s: dict, inst, P: Params) -> tuple[list, dict]:
    """The links and the fixed build (y, x, assign) of a plan saved by run.summary."""
    dns = [z.dn for z in P.sizes]
    E = sorted({(min(a, b), max(a, b)) for a, b, _ in s["pipes"]})
    y = np.zeros((len(E), len(dns)))
    for a, b, dn in s["pipes"]:
        y[E.index((min(a, b), max(a, b))), dns.index(dn)] = 1.0
    users = {u.key: i for i, u in enumerate(inst.users)}
    sources = {d.key: i for i, d in enumerate(inst.sources)}
    x, assign = np.zeros(inst.U), -np.ones(inst.U, int)
    for user, source in s["served_by"].items():
        x[users[user]], assign[users[user]] = 1.0, sources[source]
    return E, {"y": y, "x": x, "assign": assign}


def own_links_only(inst, P: Params, scens, E, fix, plan) -> float:
    """The build's expected net benefit when u_ed is capped at 0 wherever no user of d runs on e."""
    m = net.build_model(inst, P, scens, edges=E, fix=fix)
    uses = net.link_use(plan.g, plan.assign, len(m.E), inst.D)
    ub = m.ub.copy()
    ub[m.off["u"]:m.off["l"]] = (uses > 1e-9).astype(float).ravel()
    c, A, lo, hi, lb, _, integ = net._with_objective(m, scens, "expected", None, 1e-4)
    return -net._run(c, A, lo, hi, lb, ub, integ, P, None)["obj"]


def check(path: Path) -> int:
    res = json.loads(path.read_text(encoding="utf-8"))
    use_overpass_mirror()
    sakura, sites = ishikari_sites()
    inst = build_instance(ishikari_sources(sakura), sites)
    scens = default_scenarios()
    problems = 0
    for mode, r in res["modes"].items():
        rules = plan_params(Params(time_limit=res["time_limit"], solver=res["solver"]), mode)
        cases = [(name, name, r[name]) for name in rules if name in r]
        cases += [(f"best as {rule}: {b['build']}", rule, r["recounts"][f"{b['build']} counted as {rule}"])
                  for rule, b in r.get("best", {}).items() if b["build"] != rule]
        for label, rule, s in cases:
            P = rules[rule]
            E, fix = saved_build(s, inst, P)
            plan = solve(inst, P, scens, edges=E, fix=fix)
            ok = abs(plan.expected_net / M - s["expected_net_m"]) < 1e-3
            line = f"{mode:8s} {label:38s} file {s['expected_net_m']:7.3f}  counted again {plan.expected_net / M:7.3f}"
            if plan.ud.psi is not None:
                short = sum(row["coincident_mw"] > row["cap_mw"] + 1e-6 for row in link_design_loads(plan))
                line += f"  links short of their load: {short}"
                ok = ok and short == 0
            if P.loss_model == "pipe":
                own = own_links_only(inst, P, scens, E, fix, plan)
                line += f"  own links only: {own / M:7.3f}"
                ok = ok and abs(plan.expected_net - own) < 1.0
            problems += not ok
            print(line + ("" if ok else "  FAILS"), flush=True)
    print("all checks pass" if not problems else f"{problems} checks fail")
    return 1 if problems else 0


if __name__ == "__main__":
    latest = sorted(OUT.glob("*/summary.json"))
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (latest[-1] if latest else None)
    if target is None:
        raise SystemExit("no results yet: run experiments/heat_design_hours/run.py first")
    raise SystemExit(check(target))
