"""Draw the theme 5 figure: theme 1's network, then the same users allowed their own heat pump, in three scenes.

1. Theme 1's published plan, valued against kerosene.
2. Each user may also take its own air-source or ground-source heat pump, under theme 1's convention.
3. The same with Hokkaido field data for the heat pumps and the full electricity tariff.
The map shows the network and the sites around it; a small map at the top right shows all 50 sites. A number
line at the bottom left follows the value of the network: against kerosene, then against the best each user
can do alone.

Inputs (not committed, rebuilt by scripts):
  out/heat_story/base.json           base map from scripts/export_heat_story.py (OpenStreetMap, ODbL)
  out/heat_alternatives/plans.json   theme 5 plans from scripts/export_heat_alternatives.py
Output: docs/img/heat-alternatives-map.gif and a still of each scene, docs/img/heat-alternatives-<n>.png;
with --lang ja the same names with -ja (needs a Japanese font, e.g. Noto Sans CJK JP).

Run: uv run python scripts/render_heat_alternatives.py [--lang en|ja]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.colors import to_rgb
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon, Rectangle
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_readme_animation as base_map

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "out" / "heat_story" / "base.json"
PLANS = ROOT / "out" / "heat_alternatives" / "plans.json"
OUT = ROOT / "docs" / "img"

W_PX, H_PX, DPI = 1000, 620, 100
C = base_map.C
CHOICE_COLOR = {"network": C["heat"], "ashp": "#6cb6ff", "gshp": "#56d364", "kerosene": "#7d879c"}
SCENES = ("published", "theme1-rule", "full-field")
HOLD, MOVE = (34, 46, 46), 12                          # frames: each scene held, each change of scene
VIEW_KM = 3.2                                          # the main map: the network and the sites this close to it
LABEL_PT = {"zed": (7, 7, "left"), "isrd1": (-8, 4, "right"), "sakura": (8, -8, "left"),
            "nttme": (0, -14, "center")}              # data-center labels, offset in points from the marker
PANEL, FOOT = 0.41, 0.068                              # the text panel's width and the footnote band's height

TEXT = {
    "en": {
        "title": "Shared network, or a heat pump in each building?",
        "subtitle": "Theme 5: the optimization chooses for each of the 50 sites",
        "scenes": [
            {"head": "1   Theme 1's plan", "note": "Every site that is not on the network keeps its kerosene boiler",
             "lines": ["{sites} sites on a {km:.1f} km network", "Value against kerosene: {value:.1f} M yen a year"],
             "extra": []},
            {"head": "2   Own heat pumps allowed",
             "note": "Theme 1's assumptions: 25 yen/kWh, no basic charge, 50 % of Carnot",
             "lines": ["{ashp} sites take their own air-source heat pump;",
                       "the network keeps {sites} sites, {km:.1f} km", "The network adds {value:.1f} M yen a year"],
             "extra": ["Coldest day: {peak:.1f} MW from the grid", "(theme 1's network: {peak0:.2f} MW)"]},
            {"head": "3   Field data, full tariff",
             "note": "28.33 yen/kWh plus the basic charge; air-source COP 2.2 at −5 °C",
             "lines": ["No site takes its own heat pump;", "the network serves {sites} sites, {km:.1f} km",
                       "The network adds {value:.1f} M yen a year"], "extra": []},
        ],
        "legend": "Legend",
        "choice": {"network": "On the network", "ashp": "Own air-source heat pump", "kerosene": "Keeps kerosene"},
        "keys": "○ assumed site   ■ data center   □ planned",
        "gshp": "Own ground-source heat pumps are never chosen",
        "overview": "All 50 sites",
        "axis": "Value of the network (M yen a year)",
        "kerosene": "against kerosene (theme 1)",
        "band": "against each site's best alternative, six cases: {lo:.1f} to {hi:.1f}",
        "foot1": "Theme 5, first version: estimates from public data and stated assumptions, expected over 4 scenarios. "
                 "On today's facilities alone (without the assumed",
        "foot2": "fish farm, road heating and new greenhouses) the network adds {t0:.1f} to {t1:.1f} M yen a year. "
                 "Map data © OpenStreetMap contributors (ODbL).",
    },
    "ja": {
        "title": "共同の導管網か、建物ごとのヒートポンプか",
        "subtitle": "テーマ5：50か所それぞれについて、最適化で選ぶ",
        "scenes": [
            {"head": "1　テーマ1の計画", "note": "導管網につながらない建物は、灯油のボイラーのまま",
             "lines": ["{sites}か所、導管{km:.1f} km", "灯油と比べた価値：年{value:.1f}百万円"], "extra": []},
            {"head": "2　建物ごとのヒートポンプも選べる",
             "note": "テーマ1の前提：25円/kWh、基本料金なし、カルノー効率の50 %",
             "lines": ["{ashp}か所が自前の空気熱ヒートポンプを選び、", "導管網は{sites}か所・{km:.1f} kmに縮む",
                       "導管網の上乗せ：年{value:.1f}百万円"],
             "extra": ["最も寒い日の電力：{peak:.1f} MW", "（テーマ1の導管網は{peak0:.2f} MW）"]},
            {"head": "3　北海道の実測と基本料金で", "note": "28.33円/kWhと基本料金、空気熱のCOPは−5 ℃で2.2",
             "lines": ["自前のヒートポンプを選ぶ建物はなく、", "導管網は{sites}か所・{km:.1f} km",
                       "導管網の上乗せ：年{value:.1f}百万円"], "extra": []},
        ],
        "legend": "凡例",
        "choice": {"network": "導管網につなぐ", "ashp": "自前の空気熱ヒートポンプ", "kerosene": "灯油のまま"},
        "keys": "○ 仮定の候補地　■ データセンター　□ 計画中",
        "gshp": "自前の地中熱ヒートポンプは、どの場合も選ばれません",
        "overview": "50か所すべて",
        "axis": "導管網の価値（百万円/年）",
        "kerosene": "灯油と比べて（テーマ1）",
        "band": "各建物が単独でできる最善と比べて（6通り）：{lo:.1f}〜{hi:.1f}",
        "foot1": "テーマ5第一版。公開データと明示した仮定による推計値で、4つのシナリオの期待値です。"
                 "仮定の候補地（陸上養殖・道路融雪・温室の新設）を外し、",
        "foot2": "今ある施設だけにすると、導管網の上乗せは年{t0:.1f}〜{t1:.1f}百万円です。"
                 "地図データ © OpenStreetMap contributors (ODbL)",
    },
}


def ease(w: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * min(1.0, max(0.0, w)))


def fit(points: np.ndarray, aspect: float, left: float, right: float, bottom: float, top: float,
        pad: float = 0.0) -> tuple[float, float, float, float]:
    """A box of the given aspect that puts `points` inside the figure fractions left..right, bottom..top."""
    x0, y0 = points.min(axis=0) - pad
    x1, y1 = points.max(axis=0) + pad
    w, h = max(x1 - x0, 0.5) / (right - left), max(y1 - y0, 0.5) / (top - bottom)
    if w / h < aspect:
        w = h * aspect
    else:
        h = w / aspect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    vx0 = cx - ((left + right) / 2) * w
    vy0 = cy - ((bottom + top) / 2) * h
    return vx0, vx0 + w, vy0, vy0 + h


def timeline() -> list[tuple[int, int, float]]:
    """(scene from, scene to, eased weight) for every frame: hold, change, hold, change, hold, back to the start."""
    out = []
    n = len(SCENES)
    for i in range(n):
        out += [(i, i, 0.0)] * HOLD[i]
        out += [(i, (i + 1) % n, ease((f + 1) / MOVE)) for f in range(MOVE)]
    return out


def draw_outline(ax, base: list[dict], pr) -> None:
    """Sea, rivers and the coast only: the base map of the small overview."""
    meta = next(r for r in base if r["layer"] == "meta")
    ext, scale = meta["extent"], meta["scale"]
    for r in base:
        if r["layer"] in ("sea", "river"):
            for ring in r["rings"]:
                pts = base_map.decode(ring, ext, scale)
                x, y = pr(pts[:, 0], pts[:, 1])
                ax.add_patch(Polygon(np.c_[x, y], closed=True, lw=0, fc=C[r["layer"]], zorder=1))
        elif r["layer"] == "coast" or (r["layer"] == "road" and r["class"] >= 3):
            segs = []
            for line in r["lines"]:
                pts = base_map.decode(line, ext, scale)
                x, y = pr(pts[:, 0], pts[:, 1])
                segs.append(np.c_[x, y])
            color, lw, alpha = (C["coast"], 0.6, 1.0) if r["layer"] == "coast" else (C["road"], 0.3, 0.25)
            ax.add_collection(LineCollection(segs, colors=color, linewidths=lw, alpha=alpha, zorder=2))


def render_base(extent: tuple[float, float, float, float], size_px: tuple[int, int], draw) -> np.ndarray:
    fig = plt.figure(figsize=(size_px[0] / DPI, size_px[1] / DPI), dpi=DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(extent[0], extent[1]); ax.set_ylim(extent[2], extent[3]); ax.set_aspect("equal"); ax.axis("off")
    fig.patch.set_facecolor(C["land"]); ax.set_facecolor(C["land"])
    draw(ax)
    fig.canvas.draw()
    img = np.asarray(fig.canvas.buffer_rgba()).copy()
    plt.close(fig)
    return img


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="en", choices=["en", "ja"])
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    lang, out = args.lang, Path(args.out)
    base_map.LANG = lang
    T = TEXT[lang]
    if lang == "ja":
        base_map.use_japanese_fonts()
    suffix = "-ja" if lang == "ja" else ""
    base = json.loads(BASE.read_text(encoding="utf-8"))
    data = json.loads(PLANS.read_text(encoding="utf-8"))
    scenes = [data["scenes"][k] for k in SCENES]
    users, dcs = data["users"], data["dcs"]
    pr = base_map.Proj(141.30, 43.17)

    pipes_by_scene, pipe_pts = [], []
    for sc in scenes:
        pipes = {}
        for p in sc["pipes"]:
            x, y = pr(*np.array(p["path"]).T)
            xy = np.c_[x, y]
            pipe_pts += list(map(tuple, xy))
            key = tuple(sorted([tuple(np.round(xy[0], 3)), tuple(np.round(xy[-1], 3))]))
            pipes[key] = {"xy": xy, "cl": base_map.cumlen(xy), "dn": p["dn"], "flow": float(sum(p["monthly"]))}
        peak = max((q["flow"] for q in pipes.values()), default=1.0) or 1.0
        for q in pipes.values():
            q["k"] = q["flow"] / peak
        pipes_by_scene.append(pipes)
    pipe_pts = np.array(pipe_pts, float)
    uxy = np.array([pr(u["lon"], u["lat"]) for u in users], float)
    dxy = np.array([pr(d["lon"], d["lat"]) for d in dcs], float)
    centre = (pipe_pts.min(axis=0) + pipe_pts.max(axis=0)) / 2
    near = uxy[np.hypot(*(uxy - centre).T) <= VIEW_KM]
    x0, x1, y0, y1 = fit(np.r_[pipe_pts, dxy, near], W_PX / H_PX, 0.44, 0.80, 0.10, 0.95, pad=0.15)

    # The small overview at the top right: every site, and the part the main map shows.
    allpts = np.r_[uxy, dxy]
    ox0, oy0 = allpts.min(axis=0) - 0.8
    ox1, oy1 = allpts.max(axis=0) + 0.8
    ov_h = 0.34
    ov_w = ov_h * H_PX / W_PX * (ox1 - ox0) / (oy1 - oy0)
    ov_rect = [0.985 - ov_w, 0.975 - ov_h, ov_w, ov_h]
    ov_ext = (ox0, ox1, oy0, oy1)

    background = render_base((x0, x1, y0, y1), (W_PX, H_PX), lambda ax: base_map.draw_base(ax, base, pr))
    overview = render_base(ov_ext, (int(ov_w * W_PX), int(ov_h * H_PX)), lambda ax: draw_outline(ax, base, pr))

    usize = np.array([18 + 140 * math.sqrt(u["annual"] / 5000) for u in users])
    assumed = np.array([u["assumed"] for u in users])
    choice = [[st["choice"] for st in sc["sites"]] for sc in scenes]
    rgb = [np.array([to_rgb(CHOICE_COLOR[c]) for c in ch]) for ch in choice]
    active = [{st["dc"] for st in sc["sites"] if st["dc"]} for sc in scenes]

    k0 = scenes[0]["kpi"]
    values = [k0["expected_net_m"], scenes[1]["kpi"]["value_m"], scenes[2]["kpi"]["value_m"]]
    case_values = [c["value_m"] for c in data["cases"].values()]
    lo, hi = min(case_values), max(case_values)
    today = list(data["today_value_m"].values())
    words = []
    for i, sc in enumerate(scenes):
        k = sc["kpi"]
        fill = {"sites": k["sites"], "km": k["km"], "value": values[i], "ashp": k["counts"]["ashp"],
                "peak": k["peak_mw"]["network"] + k["peak_mw"]["standalone"], "peak0": k0["peak_mw"]["network"]}
        s = T["scenes"][i]
        words.append({"head": s["head"], "note": s["note"], "lines": [t.format(**fill) for t in s["lines"]],
                      "extra": [t.format(**fill) for t in s["extra"]]})

    nx, nw, ny = 0.03, 0.345, 0.232                                  # the number line runs at height ny

    def to_fig(v: float) -> float:
        return nx + nw * v / 100

    rng = np.random.default_rng(7)
    n_flakes = 320                                                  # a light snowfall: the story is winter heat
    flakes = np.c_[rng.uniform(x0, x1, n_flakes), rng.uniform(y0, y1, n_flakes)]
    flake_v = rng.uniform(0.010, 0.028, n_flakes) * (x1 - x0) / 10
    flake_s = rng.uniform(1.2, 4.5, n_flakes) * (DPI / 100) ** 2
    travel = 0.0
    frames: list[Image.Image] = []
    stills: dict[int, int] = {}
    tl = timeline()
    for fi, (a, b, w) in enumerate(tl):
        if a == b and fi + 1 < len(tl) and tl[fi + 1][0] != tl[fi + 1][1]:
            stills[a] = fi                                           # the last frame of each hold
        fig = plt.figure(figsize=(W_PX / DPI, H_PX / DPI), dpi=DPI)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.imshow(background, extent=(x0, x1, y0, y1), origin="upper", zorder=0)
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal"); ax.axis("off")
        sc = (DPI / 100) ** 2

        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, color="#dfe8f6", alpha=0.07, lw=0, zorder=1))
        flakes[:, 1] -= flake_v
        flakes[:, 0] += 0.004 * (x1 - x0) / 10 * np.sin(fi / 6 + np.arange(n_flakes))
        wrap = flakes[:, 1] < y0
        flakes[wrap, 1] = y1
        flakes[wrap, 0] = rng.uniform(x0, x1, int(wrap.sum()))
        ax.scatter(flakes[:, 0], flakes[:, 1], s=flake_s, c="#f2f6fc", alpha=0.35, lw=0, zorder=4)

        # Pipes: the ones both scenes share stay, the others fade out or in.
        travel += 0.05 * (x1 - x0) / 10
        pa, pb = pipes_by_scene[a], pipes_by_scene[b]
        shown = []
        for key in set(pa) | set(pb):
            q = pa.get(key) or pb[key]
            if key in pa and key in pb:
                vis, k = 1.0, (1 - w) * pa[key]["k"] + w * pb[key]["k"]
            elif key in pa:
                vis, k = 1 - w, pa[key]["k"]
            else:
                vis, k = w, pb[key]["k"]
            if vis <= 0.01:
                continue
            shown.append((q, vis))
            kk = math.sqrt(k)
            lw = base_map.DN_WIDTH.get(q["dn"], 2.0) * DPI / 100
            for width, alpha in ((lw * (2.5 + 4 * k), 0.08), (lw * (1.4 + 1.5 * k), 0.22), (lw, 1.0)):
                ax.plot(q["xy"][:, 0], q["xy"][:, 1], color=C["heat_deep"] if width > lw else C["heat"], lw=width,
                        alpha=vis * alpha * (0.35 + 0.65 * kk), solid_capstyle="round", zorder=5)
            L = q["cl"][-1]
            if L > 0:
                spacing = 0.13 * (x1 - x0) / 10
                n = max(1, int(L / spacing))
                s = (travel * (0.4 + 0.6 * kk) + np.arange(n) * spacing) % L
                p = base_map.point_at(q["xy"], q["cl"], s)
                ax.scatter(p[:, 0], p[:, 1], s=(4 + 26 * k) * sc, c=C["core"], alpha=vis * (0.25 + 0.6 * kk), lw=0,
                           zorder=6)

        # Sites: the colour of each one's choice, blended while the scene changes.
        col = (1 - w) * rgb[a] + w * rgb[b]
        lit = np.array([(1 - w) * (ca != "kerosene") + w * (cb != "kerosene") for ca, cb in zip(choice[a], choice[b])])
        for j in np.flatnonzero(lit > 0.01):
            ax.scatter([uxy[j, 0]], [uxy[j, 1]], s=usize[j] * 2.6 * sc, color=col[j], alpha=0.18 * lit[j], lw=0, zorder=7)
        for j in np.argsort(lit, kind="stable"):                     # chosen sites on top of the others
            size = usize[j] * (0.45 + 0.55 * lit[j]) * sc
            alpha = 0.45 + 0.55 * lit[j]
            if assumed[j]:
                ax.scatter([uxy[j, 0]], [uxy[j, 1]], s=size, facecolors="none", edgecolors=[col[j]],
                           lw=1.6 * DPI / 100, alpha=alpha, zorder=8)
            else:
                ax.scatter([uxy[j, 0]], [uxy[j, 1]], s=size, color=col[j], edgecolors=C["night"],
                           lw=0.5 * DPI / 100, alpha=alpha, zorder=8)

        on = active[b] if w > 0.5 else active[a]
        for d, (x, y) in zip(dcs, dxy):
            planned = d["status"] != "operating"
            ax.scatter([x], [y], s=520, c=C["heat"], alpha=0.12 if not planned else 0.05, lw=0, zorder=9)
            ax.scatter([x], [y], s=70, marker="s", c="none" if planned else C["core"],
                       edgecolors=C["heat"], lw=1.4, linestyle="--" if planned else "-", zorder=10)
            dx, dy, ha = LABEL_PT.get(d["key"], (8, 8, "left"))
            label = (base_map.JA["dc"] if lang == "ja" else base_map.DC_LABEL).get(d["key"], d["key"])
            ax.annotate(label, (x, y), xytext=(dx, dy), textcoords="offset points", fontsize=8.5, ha=ha, va="center",
                        color=C["ink"] if d["key"] in on else C["muted"], zorder=11,
                        bbox={"boxstyle": "round,pad=0.2", "fc": C["night"], "ec": "none", "alpha": 0.75})

        # The overview: every site and the pipes, with the main map's frame.
        oax = fig.add_axes(ov_rect)
        oax.imshow(overview, extent=ov_ext, origin="upper", zorder=0)
        oax.set_xlim(ox0, ox1); oax.set_ylim(oy0, oy1); oax.set_aspect("equal")
        oax.set_xticks([]); oax.set_yticks([])
        for sp in oax.spines.values():
            sp.set_color(C["coast"]); sp.set_linewidth(0.8)
        for q, vis in shown:
            oax.plot(q["xy"][:, 0], q["xy"][:, 1], color=C["heat"], lw=1.0, alpha=vis, solid_capstyle="round", zorder=3)
        oax.scatter(uxy[:, 0], uxy[:, 1], s=7 + 10 * lit, color=col, alpha=0.55 + 0.45 * lit, lw=0, zorder=4)
        vx0, vy0 = x0 + PANEL * (x1 - x0), y0 + FOOT * (y1 - y0)         # the part of the main map in view
        oax.add_patch(Rectangle((vx0, vy0), x1 - vx0, y1 - vy0, fill=False, ec=C["ink2"], lw=0.8, zorder=5))
        fig.text(ov_rect[0] + ov_rect[2], ov_rect[1] - 0.025, T["overview"], color=C["ink2"], fontsize=7.8, ha="right")

        # Text panel on the left.
        fig.patches.append(Rectangle((0, 0), PANEL, 1, transform=fig.transFigure, color=C["night"], alpha=0.66,
                                     zorder=1))
        tx = 0.025
        fig.text(tx, 0.94, T["title"], color=C["ink"], fontsize=13.5 if lang == "en" else 14, weight="bold")
        fig.text(tx, 0.905, T["subtitle"], color=C["ink2"], fontsize=9.5)
        for i, alpha in ((a, 1 - min(1, 2 * w) if a != b else 1.0), (b, max(0, 2 * w - 1) if a != b else 0.0)):
            if alpha <= 0.01:
                continue
            wd = words[i]
            fig.text(tx, 0.825, wd["head"], color=C["ink"], fontsize=17, weight="bold", alpha=alpha)
            fig.text(tx, 0.785, wd["note"], color=C["ink2"], fontsize=8.3, alpha=alpha)
            yy = 0.73
            for line in wd["lines"]:
                fig.text(tx, yy, line, color=C["ink"], fontsize=10.5, alpha=alpha)
                yy -= 0.037
            for line in wd["extra"]:
                fig.text(tx, yy - 0.004, line, color=C["ink2"], fontsize=8.8, alpha=alpha)
                yy -= 0.035

        lx, ly = tx, 0.49
        fig.text(lx, ly + 0.04, T["legend"], color=C["ink2"], fontsize=8.5, weight="bold")
        for j, key in enumerate(("network", "ashp", "kerosene")):
            yy = ly - 0.034 * j
            fig.text(lx, yy, "●", color=CHOICE_COLOR[key], fontsize=10)
            fig.text(lx + 0.022, yy, T["choice"][key], color=C["ink2"], fontsize=8.5)
        fig.text(lx, ly - 0.034 * 3, T["keys"], color=C["ink2"], fontsize=8.5)
        fig.text(lx, ly - 0.034 * 4, T["gshp"], color=C["ink2"], fontsize=8.5)

        # The number line: where the value of the network stands in this scene.
        fig.text(nx, 0.305, T["axis"], color=C["ink2"], fontsize=8.5)
        for xa, xb, color, lw, alpha in ((0, 100, C["bar"], 3, 1.0), (lo, hi, CHOICE_COLOR["ashp"], 7, 0.35)):
            fig.add_artist(Line2D([to_fig(xa), to_fig(xb)], [ny, ny], color=color, lw=lw, alpha=alpha,
                                  solid_capstyle="round"))
        for v in case_values:
            fig.add_artist(Line2D([to_fig(v)] * 2, [ny - 0.011, ny + 0.011], color=C["ink2"], lw=1, alpha=0.7))
        fig.add_artist(Line2D([to_fig(values[0])] * 2, [ny - 0.013, ny + 0.013], color=C["heat"], lw=2))
        for t in (0, 25, 50, 75, 100):
            fig.text(to_fig(t), ny - 0.04, f"{t}", color=C["muted"], fontsize=7.5, ha="center")
        v = (1 - w) * values[a] + w * values[b]
        fig.add_artist(Line2D([to_fig(v)], [ny], marker="o", markersize=9, color=C["core"], markeredgecolor=C["heat"],
                              markeredgewidth=1.6))
        for i, alpha in ((a, 1 - min(1, 2 * w) if a != b else 1.0), (b, max(0, 2 * w - 1) if a != b else 0.0)):
            if alpha > 0.01:                                         # only the scenes' own values, never one between
                fig.text(to_fig(values[i]), ny + 0.022, f"{values[i]:.1f}", color=C["ink"], fontsize=10,
                         weight="bold", ha="center", alpha=alpha)
        fig.add_artist(Line2D([nx + 0.004] * 2, [0.149, 0.167], color=C["heat"], lw=2))
        fig.text(nx + 0.02, 0.150, T["kerosene"], color=C["ink2"], fontsize=7.8)
        fig.add_artist(Line2D([nx, nx + 0.012], [0.128, 0.128], color=CHOICE_COLOR["ashp"], lw=6, alpha=0.35))
        fig.text(nx + 0.02, 0.120, T["band"].format(lo=lo, hi=hi), color=C["ink2"], fontsize=7.8)

        fig.patches.append(Rectangle((0, 0), 1, FOOT, transform=fig.transFigure, color=C["night"], alpha=0.72, zorder=1))
        fig.text(0.5, 0.040, T["foot1"], color=C["muted"], fontsize=6.9, ha="center")
        fig.text(0.5, 0.015, T["foot2"].format(t0=min(today), t1=max(today)), color=C["muted"], fontsize=6.9,
                 ha="center")
        fig.canvas.draw()
        img = Image.frombuffer("RGBA", fig.canvas.get_width_height(), fig.canvas.buffer_rgba(), "raw", "RGBA", 0, 1)
        frames.append(img.convert("RGB"))
        plt.close(fig)

    out.mkdir(parents=True, exist_ok=True)
    sample = Image.new("RGB", (W_PX, H_PX * 3 + 80))
    for j, fi in enumerate(sorted(stills.values())):
        sample.paste(frames[fi], (0, H_PX * j))
    keys = [C["heat"], C["heat_deep"], C["core"], C["ink"], C["ink2"], *CHOICE_COLOR.values(), "#f2f6fc"]
    for j, hexc in enumerate(keys):                          # key colours keep palette entries of their own
        sample.paste(Image.new("RGB", (60, 80), hexc), (j * 60, H_PX * 3))
    palette = sample.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = [fr.quantize(palette=palette, dither=Image.Dither.NONE) for fr in frames]
    for i, fi in sorted(stills.items()):                     # the stills in the GIF's colours: a third of the size
        pal[fi].save(out / f"heat-alternatives-{i + 1}{suffix}.png", optimize=True)
    gif = out / f"heat-alternatives-map{suffix}.gif"
    pal[0].save(gif, save_all=True, append_images=pal[1:], duration=[100] * len(pal), loop=0, optimize=True,
                disposal=1)
    print("wrote", gif, f"{gif.stat().st_size / 1e6:.1f} MB,", len(frames), "frames")


if __name__ == "__main__":
    main()
