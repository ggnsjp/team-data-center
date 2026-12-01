"""Export theme 5 plans for drawing: theme 1's published network, and the plans in which each user may also
take its own heat pump, under theme 1's convention and under Hokkaido field data with the full tariff.

Writes out/heat_alternatives/plans.json; scripts/render_heat_alternatives.py draws the figure from it. The
values of all six cases come from the results file of experiments/heat_alternatives/run.py; the plans are
solved again here, the same way, for their pipes, and checked against that file: the value, and every user's
choice. Two users of the same demand within 100 m of each other may swap places at the same value (a tie),
and the machine decides which one the solver returns; the check accepts such a swap and records it.

Run: uv run python scripts/export_heat_alternatives.py [--results results/heat_alternatives/<stamp>/results.json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from dcopt.common.geo import use_overpass_mirror
from dcopt.heat import alternatives as al
from dcopt.heat.network import Params, build_instance, default_scenarios, ishikari_sources, seeded_plan
from dcopt.heat.v1 import ishikari_sites

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "heat_alternatives"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_heat_network_v2 import ASSUMED, export_plan, r5

CASES = (("theme1", "rule"), ("full", "field"))       # the two ends of the six cases
TOL_M = 0.005                                          # M yen a year


def latest_results() -> Path | None:
    found = sorted((ROOT / "results" / "heat_alternatives").glob("*/results.json"))
    return found[-1] if found else None


def metres(a, b) -> float:
    return 1000 * float(np.hypot((a.lon - b.lon) * 111.32 * np.cos(np.radians(a.lat)), (a.lat - b.lat) * 110.57))


def compare(inst, here: list[str], ref: list[str]) -> tuple[list[str], list[str]]:
    """Users whose choice differs from the results file, apart from ties; and the ties found."""
    diff = {u for u in range(len(here)) if here[u] != ref[u]}
    ties = []
    for u in sorted(diff):
        for v in sorted(diff - {u}):
            if (u in diff and v in diff and here[u] == ref[v] and here[v] == ref[u]
                    and inst.users[u].annual_mwh == inst.users[v].annual_mwh
                    and metres(inst.users[u], inst.users[v]) < 100):
                ties.append(f"{inst.users[u].key} and {inst.users[v].key} swap places "
                            f"(same demand, {metres(inst.users[u], inst.users[v]):.0f} m apart)")
                diff -= {u, v}
    return [inst.users[u].key for u in sorted(diff)], ties


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Export theme 5 plans for the figure.")
    ap.add_argument("--results", help="results.json of experiments/heat_alternatives/run.py (default: the latest)")
    args = ap.parse_args(argv)
    path = Path(args.results) if args.results else latest_results()
    if path is None or not path.exists():
        print("no results file: run `uv run python experiments/heat_alternatives/run.py` first", file=sys.stderr)
        return 1
    res = json.loads(path.read_text(encoding="utf-8"))

    use_overpass_mirror()
    sakura, sites = ishikari_sites()
    inst = build_instance(ishikari_sources(sakura), sites)
    P, scens = Params(mode="ambient", time_limit=res["inputs"]["time_limit"]), default_scenarios()
    p = np.array([s.prob for s in scens])
    published, links = seeded_plan(inst, P, scens)                 # as experiments/heat_alternatives/run.py
    extra = sorted(set(links) | {(a, b) for a, b, _, _ in published.built})

    problems, ties = [], []
    scenes: dict[str, dict] = {}
    pub = export_plan(published, "Theme 1's published plan")
    choice = ["network" if published.x[u] > 0.5 else "kerosene" for u in range(inst.U)]
    for st, c in zip(pub["sites"], choice):
        st["choice"] = c
    pub["kpi"] = {"expected_net_m": published.expected_net / 1e6, "sites": len(published.connected),
                  "km": published.pipe_m / 1000,
                  "peak_mw": {"network": float(al.network_peak_kw(inst, P, published.ud) @ published.x) / 1000,
                              "standalone": 0.0},
                  "counts": {"network": len(published.connected), "ashp": 0, "gshp": 0,
                             "kerosene": inst.U - len(published.connected)}}
    scenes["published"] = pub
    on = set(res["E0"]["published"]["connected"])
    differ, t = compare(inst, choice, ["network" if u.key in on else "kerosene" for u in inst.users])
    ties += [f"published: {x}" for x in t]
    if differ or abs(pub["kpi"]["expected_net_m"] - res["E0"]["published"]["net_m"]) > TOL_M:
        problems.append(f"published: {pub['kpi']['expected_net_m']:.3f} here, {res['E0']['published']['net_m']:.3f} "
                        f"in the results file; other users: {differ}")

    for tk, hk in CASES:
        key = f"{tk}-{hk}"
        s = al.Setting(tariff=tk, performance=hk)
        both = al.solve_choice_kernel(inst, P, scens, s, extra_edges=extra, start=al.start_from(published, inst, P, s))
        own_total, own_choice = al.standalone_only(both.opts, p)
        d = export_plan(both.plan, key)
        choice = both.choice()
        for st, c in zip(d["sites"], choice):
            st["choice"] = c
        summ = both.summary()
        d["kpi"] = {"expected_net_m": both.expected_net / 1e6, "sites": len(both.plan.connected),
                    "km": both.plan.pipe_m / 1000, "peak_mw": summ["peak_mw"], "counts": both.counts(),
                    "own_only_m": own_total / 1e6, "own_only_counts": {k: own_choice.count(k) for k in al.CHOICES},
                    "value_m": (both.expected_net - own_total) / 1e6}
        scenes[key] = d
        ref = res["E1"][key]
        differ, t = compare(inst, choice, ref["both"]["choice"])
        ties += [f"{key}: {x}" for x in t]
        if differ or abs(d["kpi"]["value_m"] - ref["network_value_against_best_alternative_m"]) > TOL_M:
            problems.append(f"{key}: value {d['kpi']['value_m']:.3f} here, "
                            f"{ref['network_value_against_best_alternative_m']:.3f} in the results file; "
                            f"other users: {differ}")
        print(f"{key}: {d['kpi']['counts']}, {d['kpi']['km']:.2f} km, value {d['kpi']['value_m']:.3f}", flush=True)
    print(f"published: {pub['kpi']['sites']} sites, {pub['kpi']['km']:.2f} km, {pub['kpi']['expected_net_m']:.3f}")

    data = {
        "dcs": [{"key": s.key, "name_en": s.name_en, "lon": r5(s.lon), "lat": r5(s.lat), "status": s.status}
                for s in inst.sources],
        "users": [{"key": u.key, "name": u.name, "name_en": u.name_en, "kind": u.kind, "lon": r5(u.lon),
                   "lat": r5(u.lat), "annual": round(u.annual_mwh), "assumed": u.kind in ASSUMED}
                  for u in inst.users],
        "scenes": scenes,
        "cases": {k: {"tariff": c["setting"]["tariff"], "performance": c["setting"]["performance"],
                      "network_only_m": c["network_only"]["expected_net_m"],
                      "own_only_m": c["options_only"]["expected_net_m"], "both_m": c["both"]["expected_net_m"],
                      "value_m": c["network_value_against_best_alternative_m"]} for k, c in res["E1"].items()},
        "today_value_m": {k: c["network_value_against_best_alternative_m"] for k, c in res["today"].items()},
        "results_file": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "ties": ties,
        "problems": problems,
        "note": "Theme 5, first version. Several sites and data-center positions are assumptions or placeholders. "
                "Map data (c) OpenStreetMap contributors (ODbL).",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "plans.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("wrote", OUT / "plans.json")
    for msg in ties:
        print("tie:", msg)
    for msg in problems:
        print("DIFFERS:", msg, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
