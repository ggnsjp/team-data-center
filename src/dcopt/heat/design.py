"""Design hours (model v3, step B): each kind of user's heat hour by hour on ten winters of Sapporo
weather, and the few hours that can set the size of a pipe or of the central heat pump.

Model v2 sizes every pipe for the SUM of its users' peaks, each an assumed peak factor times the
user's worst-month mean (network.PEAK_FACTOR). Users do not peak at the same hour: greenhouses
heat at night, snow melting runs while it snows, buildings heat in their opening hours. Step B
sizes each pipe for the largest load its users draw TOGETHER in any hour of the record.

Hourly loads. Each kind of user belongs to a profile class made of parts; a part is a weight, an
hourly driver, the hours of the day it runs and the days it runs:

  class       part (weight)                       driver                          runs
  greenhouse  heating (1)                         15 C - outdoor temperature      17:00-07:00 every day
  snow        melting at its design output        1 while it snows and <= 2 C     every hour
  hospital    space heating (1)                   18 C - outdoor temperature      24 h every day
  office      space heating (1)                   18 C - outdoor temperature      07:00-21:00 Mon-Fri
  school      space heating (1)                   18 C - outdoor temperature      08:00-16:00 Mon-Fri
  pool        hot water (0.5), space heating (0.5) constant, 18 C - outdoor       08:00-21:00 every day
  bath        hot water (0.5), space heating (0.5) constant, 18 C - outdoor       08:00-23:00 every day
  hotel       hot water (0.5), space heating (0.5) constant, 18 C - outdoor       24 h every day
  flat        (fish farm, factory) no hourly data: v2's peak, drawn in every hour

The base temperatures and the half-and-half splits are those of the monthly model (v1.PROFILES),
so the hourly loads add up to the same energy. Each part is scaled so that its mean over the
record's years, in the months kept (January-March, November-December), equals the share of the
user's annual demand the monthly model puts in those months. Within that, the hour-by-hour
weather spreads it. Snow melting is the exception: road heating is built for a design output per
square metre (250 W/m2 in central Hokkaido) and runs at it while it snows, so its peak is that
output times the heated area (the area behind v1's demand, SNOW_MWH_PER_M2); how many hours it
snows only decides with which other loads it can coincide. The temperature in the drivers is capped at the design temperature (by
default the 99.6 % annual value of the record): colder hours are rare, and the users' own boilers
or a short shortfall cover them, as in the usual design-temperature method.

Design hours. A pipe that carries users of the classes c with peak loads F_c (MW) carries
sum_c psi_c(h) F_c in hour h, where psi_c(h) is class c's load in hour h as a share of its peak.
It is sized for the largest of these. Only hours on the upper convex hull of the points psi(h) can
be that largest one, whatever the F >= 0, so the model needs a row for those hours only
(`upper_hull`, exact). `max_hours` caps them: beyond it neighbouring hours are merged into one
row that takes, class by class, the largest of the merged hours (a load at least as large as any
of them: the rows stay on the safe side).

Shares of the peak (model v3, step C). When a data center gives off less heat in an hour than its
users would draw, each user gets a share pi of its peak from the network and its own boiler covers
the rest. Two things are read from the same hourly loads. `capped_energy`: the part of a month's
heat that a load capped at pi x its peak still adds up to, sum_h min(psi_h, pi) / sum_h psi_h.
DesignHours.on: the largest sets of classes that draw heat in the same hour; in such an hour every
user of these classes may draw its whole share, so the shares of each set must fit in the heat the
data center gives off.

Run  `uv run python -m dcopt.heat.design` prints the design temperature, each class's peak against
     v2's and the design hours.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from dcopt.heat.hourly import MONTHS, YEARS, Hours, load_hours
from dcopt.heat.v1 import DAYS, KINDS, PROFILES, SNOW_MWH_PER_M2

# profile class of each kind of user (see the module docstring)
CLASS_OF_KIND = {"greenhouse": "greenhouse", "new_greenhouse": "greenhouse", "snow": "snow",
                 "hospital": "hospital", "public": "office", "school": "school", "pool": "pool",
                 "onsen": "bath", "hotel": "hotel", "aquaculture": "flat", "factory": "flat"}
FLAT = "flat"


@dataclass(frozen=True)
class Part:
    weight: float           # share of the user's annual demand
    driver: str             # "dh15", "dh18" (degree-hours), "on" (constant), "melt" (snow melting)
    window: tuple[int, int]  # clock hours [start, end) the part runs in; (0, 24) all day
    weekdays_only: bool     # Monday to Friday only
    profile: str            # v1.PROFILES key whose share of the kept months scales the part


# Every window and day rule names its basis; docs/data-sources.md ("Design hours") has the sources and URLs.
# WEBPRO: the standard room-use conditions of the energy standard for non-residential buildings
# (平成28年省エネルギー基準 標準室使用条件の詳細, Building Research Institute).
CLASSES: dict[str, tuple[tuple[Part, ...], str]] = {
    "greenhouse": ((Part(1.0, "dh15", (17, 7), False, "greenhouse"),),
                   "heated at night only, 17:00-07:00 (the 14 night hours of the heating degree-hour method "
                   "of Ohyama and Kozai 2008; the sun covers the day); 15 C as v1 (the Hokkaido Research "
                   "Organization's greenhouse study heats to 13 C)"),
    "snow": ((Part(1.0, "melt", (0, 24), False, "snow"),),
             "runs while it snows (precipitation or snowfall in the hour) and the air is at most 2 C, the "
             "first two tests of Sapporo City's operating flow chart; its road-surface test, the anti-icing "
             "mode and pre-heating are left out"),
    "hospital": ((Part(1.0, "dh18", (0, 24), False, "building"),),
                 "wards heated 24 h every day (WEBPRO 病室)"),
    "office": ((Part(1.0, "dh18", (7, 21), True, "building"),),
               "public buildings heated 07:00-21:00 on weekdays (WEBPRO 事務室: 241 days a year)"),
    "school": ((Part(1.0, "dh18", (8, 16), True, "school"),),
               "classrooms heated 08:00-16:00 on weekdays (WEBPRO 小中学校の教室: 196 days a year; the "
               "school holidays are not modelled)"),
    "pool": ((Part(0.5, "on", (8, 21), False, "flat"), Part(0.5, "dh18", (8, 21), False, "building")),
             "open 08:00-21:00 every day (WEBPRO 一般競技用体育館, whose rooms include 水泳場); pool and hot "
             "water spread evenly over the opening hours (warm-up spread by the users' own storage)"),
    "bath": ((Part(0.5, "on", (8, 23), False, "flat"), Part(0.5, "dh18", (8, 23), False, "building")),
             "open 08:00-23:00 every day (WEBPRO 浴場施設の浴室); bath and hot water spread evenly over "
             "the opening hours"),
    "hotel": ((Part(0.5, "on", (0, 24), False, "flat"), Part(0.5, "dh18", (0, 24), False, "building")),
              "heated 24 h (WEBPRO: lobby and front desk 0-24 h, guest rooms 19-10 h); hot water drawn "
              "evenly through the day from the hotel's storage tank"),
}
DESIGN_BASIS = ("JMA hourly observations, Sapporo 2016-2025, January-March and November-December (data/jma); "
                "each kind of user's heat hour by hour from its profile class, scaled to the monthly model's energy; "
                "outdoor temperature capped at the design temperature, the 99.6 % annual hourly value of the record; "
                "road heating at its design output, 250 W/m2 in central Hokkaido (Sapporo City's design basis; "
                "the Hokkaido Regional Development Bureau's road design manual as quoted in CERI's 2016 guideline, "
                "table 1-2), while it snows")
DESIGN_PCT = 99.6           # annual percentile of the hourly temperature used as the design temperature
MELT_MAX_C = 2.0            # road heating runs only at or below this outdoor temperature (Sapporo City)
SNOW_DESIGN_W_M2 = 250.0    # design output of road heating in central Hokkaido (道央), W per m2
# classes whose peak is a design output rather than the energy spread over the hours: MW per MWh/yr
FIXED_PEAK = {"snow": SNOW_DESIGN_W_M2 / 1e6 / SNOW_MWH_PER_M2}
MAX_HOURS = 64              # design-hour rows per pipe before neighbouring hours are merged
# shares of a user's peak at which `capped_energy` reads the heat a capped load still gets (step C);
# the model joins these points by straight lines, which lie on or under the true curve
SHARE_GRID = (0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
ON_TOL = 1e-9               # a class draws heat in an hour when its load is above this share of its peak


def _months_share(profile: str) -> float:
    """Share of the annual demand the monthly model (v1.PROFILES) puts in the kept months."""
    return float(sum(PROFILES[profile][m - 1] for m in MONTHS))


def _in_window(clock_end: np.ndarray, window: tuple[int, int]) -> np.ndarray:
    """Hours (h-1, h] that lie in the clock window [start, end), end <= start meaning overnight."""
    start, end = window
    if (start, end) == (0, 24):
        return np.ones(clock_end.size, bool)
    h = np.where(clock_end == 0, 24, clock_end)              # the hour ending at midnight is 24
    if start < end:
        return (h > start) & (h <= end)
    return (h > start) | (h <= end)


def design_temperature(hrs: Hours, pct: float = DESIGN_PCT) -> float:
    """The hourly temperature exceeded in pct % of all the hours of the record's years (an annual
    percentile: the colder hours all fall in the kept months, so the summer months need not be read)."""
    n_years = len(set(hrs.year.tolist()))
    k = (1 - pct / 100) * 8760 * n_years                     # hours colder than the design value
    t = np.sort(hrs.t_c)
    return float(np.interp(k, np.arange(1, t.size + 1), t))


def _driver(hrs: Hours, part: Part, t_cap: float | None) -> np.ndarray:
    t = hrs.t_c if t_cap is None else np.maximum(hrs.t_c, t_cap)
    if part.driver == "dh15":
        x = np.maximum(0.0, 15.0 - t)
    elif part.driver == "dh18":
        x = np.maximum(0.0, 18.0 - t)
    elif part.driver == "on":
        x = np.ones(hrs.n)
    elif part.driver == "melt":
        x = (((hrs.precip_any) | (hrs.snow_cm >= 1)) & (hrs.t_c <= MELT_MAX_C)).astype(float)
    else:
        raise ValueError(f"unknown driver {part.driver!r}")
    on = _in_window(hrs.clock, part.window)
    if part.weekdays_only:
        on &= hrs.weekday < 5
    return np.where(on, x, 0.0)


def class_load(hrs: Hours, cls: str, t_cap: float | None) -> np.ndarray:
    """MW per MWh/yr of annual demand in every hour of the record. Each part is scaled on the
    uncapped weather (the energy), then evaluated on the capped temperature (the design load).
    A class with a design output (FIXED_PEAK) runs at it in the hours its driver is on."""
    n_years = len(set(hrs.year.tolist()))
    out = np.zeros(hrs.n)
    if cls in FIXED_PEAK:
        on = sum(_driver(hrs, part, t_cap) for part in CLASSES[cls][0])
        return FIXED_PEAK[cls] * (on > 0)
    for part in CLASSES[cls][0]:
        energy = _driver(hrs, part, None).sum() / n_years    # driver-hours in the kept months of a mean year
        if energy <= 0:
            continue
        out += part.weight * _months_share(part.profile) * _driver(hrs, part, t_cap) / energy
    return out


def upper_hull(points: np.ndarray, tol: float = 1e-9) -> np.ndarray:
    """Indices of the points that are the largest in some direction w >= 0: the vertices of the upper
    convex hull. For any F >= 0, max over all points of p . F equals the max over these."""
    from scipy.optimize import linprog
    pts = np.asarray(points, float)
    m, c = pts.shape
    if m == 0:
        return np.zeros(0, int)
    uniq, first = np.unique(np.round(pts, 12), axis=0, return_index=True)
    order = np.argsort(-uniq.sum(axis=1), kind="stable")
    kept: list[int] = []                                     # Pareto filter (no point at least as large everywhere)
    for i in order:
        p = uniq[i]
        if kept and (uniq[kept] >= p - tol).all(axis=1).any():
            continue
        kept.append(i)
    cand = uniq[kept]
    idx0 = first[kept]

    def beats(i: int, S: list[int]) -> tuple[float, np.ndarray]:
        """max t s.t. w . (p_i - p_s) >= t for all s in S, w >= 0, sum w = 1; and the w."""
        diff = cand[i][None, :] - cand[S]
        res = linprog(np.r_[np.zeros(c), -1.0],
                      A_ub=np.c_[-diff, np.ones(len(S))], b_ub=np.zeros(len(S)),
                      A_eq=np.r_[np.ones(c), 0.0][None, :], b_eq=[1.0],
                      bounds=[(0, None)] * c + [(None, None)], method="highs")
        return -res.fun, res.x[:c]

    dirs = np.r_[np.eye(c), np.ones((1, c)) / c]
    S = sorted({int(np.argmax(cand @ w)) for w in dirs})
    covered: set[int] = set()            # shown redundant against S; S only grows, so they stay redundant
    changed = True
    while changed:
        changed = False
        for i in range(len(cand)):
            if i in S or i in covered:
                continue
            t, w = beats(i, S)
            if t <= tol:
                covered.add(i)
                continue
            j = int(np.argmax(cand @ w))     # the largest point in the direction where p_i beats S
            for new in {j, i} if cand[i] @ w >= cand[j] @ w - tol else {j}:
                if new not in S:
                    S.append(new)
                    changed = True
    final = sorted(set(S))
    for s in list(final):                    # drop points the others cover, one at a time
        others = [x for x in final if x != s]
        if others and beats(s, others)[0] <= tol:
            final.remove(s)
    return np.sort(idx0[final])


def merge_hours(points: np.ndarray, k: int) -> tuple[np.ndarray, list[list[int]]]:
    """At most k rows that are each at least as large as the points they stand for: points are
    grouped greedily around the k largest-sum points (nearest in max-norm) and each group becomes
    its class-by-class maximum."""
    pts = np.asarray(points, float)
    if len(pts) <= k:
        return pts.copy(), [[i] for i in range(len(pts))]
    centres = list(np.argsort(-pts.sum(axis=1), kind="stable")[:k])
    dist = np.abs(pts[:, None, :] - pts[None, centres, :]).max(axis=2)       # n x k
    group = dist.argmin(axis=1)
    groups = [list(np.flatnonzero(group == g)) for g in range(k)]
    groups = [g for g in groups if g]
    return np.array([pts[g].max(axis=0) for g in groups]), groups


@dataclass(frozen=True)
class DesignHours:
    classes: tuple[str, ...]          # the hourly classes, in the column order of psi
    peak_per_mwh: dict                # class -> MW of design load per MWh/yr of annual demand
    psi: np.ndarray                   # rows x classes: each class's load as a share of its peak
    rows: tuple[tuple[str, ...], ...]  # the record hours each row stands for (one, or several merged)
    design_t: float | None            # the temperature cap (C), None for none
    n_record: int                     # hours in the record
    n_hull: int                       # hours on the upper hull before any merging
    years: tuple[int, int]
    on: np.ndarray | None = None      # sets x classes (0/1): the largest sets of classes that draw heat in
                                      # the same hour of the record (step C)

    @property
    def exact(self) -> bool:
        return all(len(r) == 1 for r in self.rows)


@lru_cache(maxsize=16)
def design_hours(classes: tuple[str, ...], alpha: float = 1.0, design_pct: float | None = DESIGN_PCT,
                 max_hours: int = MAX_HOURS, years: tuple[int, int] = YEARS) -> DesignHours:
    """The design hours for users of these hourly classes (FLAT excluded: it draws its peak in every
    hour). alpha < 1 sizes for alpha x each user's peak: the share psi is then min(psi / alpha, 1)."""
    hrs = load_hours(years)
    t_cap = design_temperature(hrs, design_pct) if design_pct is not None else None
    cls = tuple(c for c in classes if c != FLAT)
    loads = np.array([class_load(hrs, c, t_cap) for c in cls]).T if cls else np.zeros((hrs.n, 0))
    peak = loads.max(axis=0) if cls else np.zeros(0)
    psi = np.minimum(np.divide(loads, alpha * peak, out=np.zeros_like(loads), where=peak > 0), 1.0)
    if not cls:
        return DesignHours((), {}, np.zeros((1, 0)), (("any hour",),), t_cap, hrs.n, 1, years, np.ones((1, 0)))
    hull = upper_hull(psi)
    rows_psi, groups = merge_hours(psi[hull], max_hours)
    rows = tuple(tuple(hrs.label(int(hull[i])) for i in g) for g in groups)
    return DesignHours(cls, {c: float(p) for c, p in zip(cls, peak)}, rows_psi, rows, t_cap, hrs.n,
                       len(hull), years, largest_sets(psi > ON_TOL))


def largest_sets(on: np.ndarray) -> np.ndarray:
    """The rows of a 0/1 matrix that are not inside another row: of the sets of classes that draw heat
    in the same hour, the largest ones (sets x classes, 0/1, in a fixed order)."""
    sets = np.unique(np.asarray(on, bool), axis=0)
    keep = [i for i, a in enumerate(sets)
            if not any(j != i and (b >= a).all() for j, b in enumerate(sets))]
    return sets[keep][::-1].astype(float)


@lru_cache(maxsize=16)
def capped_energy(classes: tuple[str, ...], alpha: float = 1.0, design_pct: float | None = DESIGN_PCT,
                  years: tuple[int, int] = YEARS) -> dict[str, np.ndarray]:
    """Step C. For each hourly class, (kept months) x (SHARE_GRID): the part of the month's heat that
    a user of the class still gets when its draw is capped at pi x its sized peak (alpha x its peak),
    for every pi of SHARE_GRID: sum_h min(psi_h, pi) / sum_h psi_h over the hours of the month in the
    record, with psi_h the load as a share of the sized peak. It is 0 at pi = 0, grows more and more
    slowly, and is 1 at pi = 1 when alpha = 1. A month in which the class draws nothing on the record
    is a row of nan."""
    hrs = load_hours(years)
    t_cap = design_temperature(hrs, design_pct) if design_pct is not None else None
    grid = np.array(SHARE_GRID)
    out = {}
    for c in classes:
        if c == FLAT:
            continue
        load = class_load(hrs, c, t_cap)
        peak = float(load.max())
        share = load / (alpha * peak) if peak > 0 else np.zeros_like(load)
        rows = []
        for m in MONTHS:
            x = share[hrs.month == m]
            total = float(x.sum())
            rows.append(np.minimum(x[:, None], grid[None, :]).sum(axis=0) / total if total > 0
                        else np.full(grid.size, np.nan))
        out[c] = np.array(rows)
    return out


def v2_peak_per_mwh(kind: str) -> float:
    """Model v2's design load per MWh/yr: the peak factor times the worst month's mean (normals)."""
    from dcopt.heat.network import PEAK_FACTOR
    prof = PROFILES[KINDS[kind][2]]
    return PEAK_FACTOR[kind] * max(f / (24 * d) for f, d in zip(prof, DAYS))


def summary(years: tuple[int, int] = YEARS) -> dict:
    hrs = load_hours(years)
    t_d = design_temperature(hrs)
    cls = tuple(CLASSES)
    dh = design_hours(cls, years=years)
    kinds = {}
    for kind, c in CLASS_OF_KIND.items():
        v2 = v2_peak_per_mwh(kind)
        v3 = dh.peak_per_mwh.get(c, v2)
        kinds[kind] = {"class": c, "v2_mw_per_gwh": 1000 * v2, "v3_mw_per_gwh": 1000 * v3,
                       "full_load_h": 1 / v3 if v3 > 0 else float("inf")}
    melt = float((class_load(hrs, "snow", t_d) > 0).sum()) / len(set(hrs.year.tolist()))
    return {"years": years, "hours": hrs.n, "filled_t": hrs.n_filled_t, "design_t": t_d, "melt_hours": melt,
            "coldest": float(hrs.t_c.min()), "kinds": kinds, "n_hull": dh.n_hull, "rows": len(dh.rows),
            "exact": dh.exact, "row_hours": dh.rows, "psi": dh.psi, "classes": dh.classes}


def main(argv: list[str]) -> None:
    s = summary()
    print(f"record {s['years'][0]}-{s['years'][1]}, months {MONTHS}: {s['hours']} hours "
          f"({s['filled_t']} temperatures filled); coldest {s['coldest']:.1f} C; "
          f"design temperature ({DESIGN_PCT} %) {s['design_t']:.1f} C")
    print(f"{'kind':16s} {'class':10s} {'v2 MW/GWh':>9s} {'v3 MW/GWh':>9s} {'ratio':>6s} {'full-load h':>11s}")
    for kind, k in s["kinds"].items():
        print(f"{kind:16s} {k['class']:10s} {k['v2_mw_per_gwh']:9.3f} {k['v3_mw_per_gwh']:9.3f} "
              f"{k['v3_mw_per_gwh'] / k['v2_mw_per_gwh']:6.2f} {k['full_load_h']:11.0f}")
    print(f"road heating runs {s['melt_hours']:.0f} hours a year by its rule")
    print(f"upper hull: {s['n_hull']} hours; rows: {s['rows']} (exact: {s['exact']})")
    for r, p in zip(s["row_hours"], s["psi"]):
        print("  " + ", ".join(r[:3]) + (f" (+{len(r) - 3})" if len(r) > 3 else "") + "  "
              + " ".join(f"{c}={v:.2f}" for c, v in zip(s["classes"], p)))


if __name__ == "__main__":
    main(sys.argv[1:])
