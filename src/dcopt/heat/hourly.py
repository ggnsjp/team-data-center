"""Hourly weather at Sapporo for sizing pipes on design hours (model v3, step B).

The design-hour sizing (dcopt.heat.design) needs each hour's temperature and snowfall: the
greenhouses heat at night, snow melting runs while it snows, buildings heat in their opening
hours, and the hours in which these loads add up to the most are the hours the pipes must carry.

Data   JMA 過去の気象データ検索, the hourly view (1時間ごとの値) of station 47412, the same
       station as the daily data of dcopt.heat.weather. Only the heating season is kept:
       January to March and November to December of each year. One CSV per year under
       data/jma/, committed like the daily files. Hour h is JMA's label: the observation at h:00
       (JST); precipitation, snowfall and radiation are the totals of the hour before it, and
       hour 24 is midnight at the end of the day.
Run    `uv run python -m dcopt.heat.hourly 2016 2025` fetches the missing years, one page per
       day (about 150 pages a year), with a pause between requests.
Terms  As data/jma/README.md: 出典：気象庁ホームページ. The hourly tables were converted to one
       CSV per year; the values are unchanged.
"""
from __future__ import annotations

import re
import sys
import time
from calendar import monthrange
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from dcopt.heat.weather import BLOCK_NO, CACHE_DIR, DELAY_S, PREC_NO, _get, _num, _row_cells

URL = ("https://www.data.jma.go.jp/obd/stats/etrn/view/hourly_s1.php"
       "?prec_no={prec}&block_no={block}&year={year}&month={month}&day={day}&view=p1")
MONTHS = (1, 2, 3, 11, 12)             # the heating season kept: every design hour falls in it
YEARS = (2016, 2025)                   # ten recent years
COMMAND = f"uv run python -m dcopt.heat.hourly {YEARS[0]} {YEARS[1]}"
COLUMNS = ("t_c", "precip_mm", "snow_cm", "wind_ms", "rad_mj")
# (group label, sublabel) of each kept column in the page's two-row header
_HEADER = {"t_c": ("気温", ""), "precip_mm": ("降水量", ""), "snow_cm": ("雪", "降雪"),
           "wind_ms": ("風向・風速", "風速"), "rad_mj": ("全天日射量", "")}
_NIL = ("--", "---")                   # no phenomenon (no rain, no snow): zero
_MISSING = ("×", "x", "///")           # not observed: missing


def _cell(text: str) -> str:
    """One data cell, canonical: '--' (nothing fell) stays '--'; a blank cell (radiation is not
    measured at night) and the not-observed marks '×' and '///' become ''; a number keeps its value
    (JMA's quality marks after it, ')' 準正常値 and ']' 資料不足値, are dropped)."""
    t = text.strip()
    if t in _NIL:
        return "--"
    if t == "" or t in _MISSING:
        return ""
    v = _num(t)
    return "" if v is None else f"{v:g}"


def _labels(header: list[list[tuple[str, int, int]]], ncol: int) -> list[tuple[str, str]]:
    """(group, sublabel) of every column of a multi-row header (colspan and rowspan filled in)."""
    grid: list[list[str | None]] = [[None] * ncol for _ in header]
    for ri, cells in enumerate(header):
        col = 0
        for text, cs, rs in cells:
            while col < ncol and grid[ri][col] is not None:
                col += 1
            for dr in range(rs):
                for dc in range(cs):
                    if ri + dr < len(header) and col + dc < ncol:
                        grid[ri + dr][col + dc] = text
            col += cs
    out = []
    for i in range(ncol):
        g = re.sub(r"\(.*?\)", "", grid[0][i] or "")
        sub = next((grid[r][i] for r in range(1, len(header)) if grid[r][i] and grid[r][i] != grid[0][i]), "")
        out.append((g, sub))
    return out


def parse_day(html: str) -> dict[str, list[str]]:
    """The 24 hourly cells of one day page, canonical (see _cell): {column: [cell for hours 1..24]}
    for COLUMNS. Columns are found through the table's header, so a reordering of the page does not
    break it. A precipitation of '0' is JMA's trace (some, under 0.5 mm), '--' is none."""
    rows = [_row_cells(r) for r in re.findall(r'<tr class="mtx"[^>]*>.*?</tr>', html, re.S)]
    data = [cs for cs in rows if cs and cs[0][0].isdigit()]
    header = [cs for cs in rows if not (cs and cs[0][0].isdigit())]
    if len(data) != 24 or not header:
        raise ValueError(f"unexpected JMA hourly page: {len(data)} hour rows")
    ncol = len(data[0])
    if any(len(cs) != ncol for cs in data):
        raise ValueError("unexpected JMA hourly page: rows of unequal length")
    labels = _labels(header, ncol)
    out: dict[str, list[str]] = {}
    for key, (group, sub) in _HEADER.items():
        hits = [i for i, (g, s) in enumerate(labels) if g == group and (s == sub or not sub)]
        if len(hits) != 1:
            raise ValueError(f"unexpected JMA hourly page: column {group}/{sub} found {len(hits)} times")
        out[key] = [_cell(cs[hits[0]][0]) for cs in data]
    if [int(cs[0][0]) for cs in data] != list(range(1, 25)):
        raise ValueError("unexpected JMA hourly page: hours are not 1..24")
    return out


def fetch_day(year: int, month: int, day: int, delay: float = DELAY_S, timeout: float = 60.0,
              attempts: int = 3) -> dict:
    url = URL.format(prec=PREC_NO, block=BLOCK_NO, year=year, month=month, day=day)
    for attempt in range(1, attempts + 1):
        try:
            return parse_day(_get(url, timeout))
        except Exception as e:                              # noqa: BLE001 - report and retry
            if attempt == attempts:
                raise RuntimeError(f"JMA hourly {year}-{month:02d}-{day:02d}: {e}") from e
            time.sleep(2 * delay * 2 ** (attempt - 1))
    raise RuntimeError("unreachable")


def year_csv(year: int) -> Path:
    return CACHE_DIR / f"sapporo_{BLOCK_NO}_hourly_{year}.csv"


def fetch_year(year: int, delay: float = DELAY_S, force: bool = False, log=None) -> Path:
    """Fetch every day of MONTHS and write one CSV for the year; the file appears only once the whole
    year is in, so an interrupted fetch never leaves part of a year."""
    out = year_csv(year)
    if out.exists() and not force:
        return out
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    lines = ["month,day,hour," + ",".join(COLUMNS)]
    for month in MONTHS:
        for day in range(1, monthrange(year, month)[1] + 1):
            d = fetch_day(year, month, day, delay)
            for h in range(24):
                lines.append(f"{month},{day},{h + 1}," + ",".join(d[c][h] for c in COLUMNS))
            time.sleep(delay)
        if log:
            log(f"{year}-{month:02d} done")
    part = out.with_name(out.name + ".part")
    part.write_text("\n".join(lines) + "\n", encoding="utf-8")
    part.replace(out)
    return out


@dataclass(frozen=True)
class Hours:
    """Hourly observations of the kept months, in time order. A missing temperature is filled by
    linear interpolation in time and counted; a missing precipitation or snowfall counts as none."""
    year: np.ndarray        # int
    month: np.ndarray
    day: np.ndarray
    hour: np.ndarray        # 1..24, JMA's label
    t_c: np.ndarray
    precip_mm: np.ndarray   # 0 for none and for a trace
    precip_any: np.ndarray  # bool: some precipitation, a trace (JMA's 0.0) included
    snow_cm: np.ndarray
    wind_ms: np.ndarray     # nan where not observed
    rad_mj: np.ndarray      # 0 at night (not measured)
    n_filled_t: int = 0

    @property
    def n(self) -> int:
        return len(self.t_c)

    @property
    def clock(self) -> np.ndarray:
        """Clock hour 0..23 at the end of each hour (JMA's hour 24 is 0)."""
        return self.hour % 24

    @property
    def weekday(self) -> np.ndarray:
        """0 = Monday .. 6 = Sunday, of JMA's day (hour 24 belongs to the day it ends)."""
        dates = np.array([f"{y:04d}-{m:02d}-{d:02d}" for y, m, d in zip(self.year, self.month, self.day)],
                         dtype="datetime64[D]")
        return ((dates.astype("int64") + 3) % 7).astype(int)      # 1970-01-01 was a Thursday

    def label(self, i: int) -> str:
        return f"{self.year[i]:04d}-{self.month[i]:02d}-{self.day[i]:02d} {self.hour[i]:02d}:00"


def _read(path: Path) -> dict[str, np.ndarray]:
    """One year's CSV: numbers as floats, '--' as 0 (with precip_any False), '' as nan."""
    with path.open(encoding="utf-8") as f:
        head = f.readline().strip().split(",")
        rows = [line.rstrip("\n").split(",") for line in f if line.strip()]
    cols = {k: [r[i] for r in rows] for i, k in enumerate(head)}
    num = lambda xs: np.array([0.0 if x == "--" else (float(x) if x else np.nan) for x in xs])   # noqa: E731
    out = {k: num(cols[k]) for k in ("month", "day", "hour", *COLUMNS)}
    out["precip_any"] = np.array([x not in ("--", "") for x in cols["precip_mm"]])
    return out


def load_hours(years: tuple[int, int] = YEARS) -> Hours:
    """The committed hourly CSVs of the years, joined in time order (FileNotFoundError names the
    missing years and the command that fetches them)."""
    missing = [y for y in range(years[0], years[1] + 1) if not year_csv(y).exists()]
    if missing:
        raise FileNotFoundError(f"hourly JMA data missing for {missing}: run `{COMMAND}`")
    parts = []
    for y in range(years[0], years[1] + 1):
        r = _read(year_csv(y))
        r["year"] = np.full(r["t_c"].size, y)
        parts.append(r)
    c = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    t = c["t_c"].copy()
    bad = ~np.isfinite(t)
    if bad.any():
        idx = np.arange(t.size)
        t[bad] = np.interp(idx[bad], idx[~bad], t[~bad])
    zero = lambda a: np.where(np.isfinite(a), a, 0.0)    # noqa: E731
    return Hours(c["year"].astype(int), c["month"].astype(int), c["day"].astype(int), c["hour"].astype(int),
                 t, zero(c["precip_mm"]), c["precip_any"], zero(c["snow_cm"]), c["wind_ms"],
                 zero(c["rad_mj"]), int(bad.sum()))


def main(argv: list[str]) -> None:
    start, end = (int(a) for a in argv[:2]) if len(argv) >= 2 else YEARS
    for y in range(start, end + 1):
        t0 = time.perf_counter()
        path = fetch_year(y, log=lambda s: print(s, flush=True))
        print(f"{y}: {path.name} ({time.perf_counter() - t0:.0f} s)", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
