"""Task A: one-at-a-time tornado on the representative day.

Each parameter in harness.RANGES is swept to its lo and hi bound with
everything else at baseline. All parameters run on the depot-only ev20
smart_baseline day except bsfc_g_per_kwh, which runs on the diesel day
(depot-only ev00 smart_baseline) because an all-EV day burns no diesel.

Outputs (in fleetops/uq/):
    tornado.csv                      one row per parameter, all metrics
    tornado_completion_pct.svg       per-metric tornado, ranked by swing
    tornado_cost_usd_day.svg
    tornado_grid_kwh_day.svg
The diesel-day bsfc row appears in the CSV; the SVGs chart the ev20-day
parameters on one honest axis and carry the bsfc result as a footnote
(its $/day baseline is the diesel day's, a different axis).
"""

from __future__ import annotations

import os
from typing import Dict, List

from . import harness

METRICS = [
    ("completion_pct", "task completion", "%", "%.1f"),
    ("cost_usd_day", "energy cost", "$/day", "%.0f"),
    ("grid_kwh_day", "grid energy", "kWh/day", "%.0f"),
]

CSV_HEADER_NOTE = (
    "# tornado.csv - one-at-a-time sensitivity, representative depot-only "
    "smart_baseline day\n"
    "# All ranges are ASSUMED-RANGE (documented plausible bounds, not "
    "measured distributions):\n"
)


def compute() -> Dict:
    """Run the whole tornado; -> {"base_ev20", "base_ev00", "rows"}."""
    base_ev20 = harness.run_representative_day()
    base_ev00 = harness.run_representative_day(n_ev=0)
    rows: List[dict] = []
    for name in harness.PARAM_ORDER:
        lo, hi, base, unit, note = harness.RANGES[name]
        diesel_day = name == "bsfc_g_per_kwh"
        n_ev = 0 if diesel_day else 20
        base_m = base_ev00 if diesel_day else base_ev20
        m_lo = harness.run_representative_day({name: lo}, n_ev=n_ev)
        m_hi = harness.run_representative_day({name: hi}, n_ev=n_ev)
        row = {"param": name, "unit": unit, "note": note,
               "day": "depot_only_ev00" if diesel_day
               else "depot_only_ev20",
               "lo": lo, "baseline": base, "hi": hi}
        for key, _label, _unit, _fmt in METRICS:
            row["%s_lo" % key] = m_lo[key]
            row["%s_base" % key] = base_m[key]
            row["%s_hi" % key] = m_hi[key]
            row["%s_swing" % key] = m_hi[key] - m_lo[key]
        rows.append(row)
    return {"base_ev20": base_ev20, "base_ev00": base_ev00, "rows": rows}


def write_csv(result: Dict, path: str) -> None:
    rows = result["rows"]
    cols = ["param", "unit", "day", "lo", "baseline", "hi"]
    for key, _l, _u, _f in METRICS:
        cols += ["%s_lo" % key, "%s_base" % key, "%s_hi" % key,
                 "%s_swing" % key]
    cols.append("note")
    lines = [CSV_HEADER_NOTE.rstrip("\n")]
    for name in harness.PARAM_ORDER:
        lo, hi, base, unit, note = harness.RANGES[name]
        lines.append("#   ASSUMED-RANGE %s: %g .. %g (baseline %g %s; %s)"
                     % (name, lo, hi, base, unit, note))
    lines.append("# metrics: completion_pct (%), cost_usd_day "
                 "($ energy+diesel/day), grid_kwh_day (grid-side kWh/day)."
                 " swing = value(hi) - value(lo).")
    lines.append("# ev20-day rows sorted by |cost_usd_day_swing| "
                 "descending; diesel-day (ev00) rows follow the separator "
                 "below and are ranked only within-day (their baseline is "
                 "a different day/axis).")
    lines.append("# NOTE plug_kw's excursion is one-sided: its baseline "
                 "equals its low bound (150 kW), so cost_usd_day_lo == "
                 "cost_usd_day_base and the swing is hi-vs-baseline, not "
                 "a symmetric hi-lo like the other rows.")
    lines.append(",".join(cols))

    def emit(r):
        out = []
        for c in cols:
            v = r[c]
            out.append(("%.10g" % v) if isinstance(v, float) else str(v))
        lines.append(",".join(out))

    ev20 = [r for r in rows if r["day"] == "depot_only_ev20"]
    ev00 = [r for r in rows if r["day"] == "depot_only_ev00"]
    for r in sorted(ev20, key=lambda r: -abs(r["cost_usd_day_swing"])):
        emit(r)
    lines.append("# --- diesel-day (depot_only_ev00) rows below: swept "
                 "around a different baseline; NOT rankable against the "
                 "ev20 rows above ---")
    for r in sorted(ev00, key=lambda r: -abs(r["cost_usd_day_swing"])):
        emit(r)
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# SVG tornado (static file, light surface; palette pair validated with the
# dataviz skill's validate_palette.js this session: blue #2a78d6 / orange
# #eb6834 on #fcfcfb - all checks PASS)
# ---------------------------------------------------------------------------
_SURFACE = "#fcfcfb"
_INK = "#0b0b0b"
_INK2 = "#52514e"
_GRID = "#e5e4e0"
_LO_COLOR = "#2a78d6"   # parameter at LOW end of its range
_HI_COLOR = "#eb6834"   # parameter at HIGH end of its range


def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _rounded_bar(x0: float, x1: float, y: float, h: float, color: str,
                 r: float = 4.0) -> str:
    """Horizontal bar anchored at x0 (baseline side square, outer end
    rounded). Degenerate widths render as nothing."""
    w = abs(x1 - x0)
    if w < 0.25:
        return ""
    r = min(r, w, h / 2.0)
    if x1 >= x0:  # rounds the right end
        d = ("M%.2f,%.2f h%.2f a%.2f,%.2f 0 0 1 %.2f,%.2f v%.2f "
             "a%.2f,%.2f 0 0 1 -%.2f,%.2f h-%.2f z"
             % (x0, y, w - r, r, r, r, r, h - 2 * r, r, r, r, r, w - r))
    else:         # rounds the left end
        d = ("M%.2f,%.2f h-%.2f a%.2f,%.2f 0 0 0 -%.2f,%.2f v%.2f "
             "a%.2f,%.2f 0 0 0 %.2f,%.2f h%.2f z"
             % (x0, y, w - r, r, r, r, r, h - 2 * r, r, r, r, r, w - r))
    return '<path d="%s" fill="%s"/>' % (d, color)


def write_svg(result: Dict, metric_key: str, path: str) -> None:
    label, unit, fmt = None, None, None
    for k, lab, u, f in METRICS:
        if k == metric_key:
            label, unit, fmt = lab, u, f
    assert label is not None, metric_key

    base = result["base_ev20"][metric_key]
    rows = [r for r in result["rows"] if r["day"] == "depot_only_ev20"]
    rows = sorted(rows, key=lambda r: -abs(r["%s_swing" % metric_key]))
    bsfc = [r for r in result["rows"] if r["param"] == "bsfc_g_per_kwh"][0]

    left, right, top = 250.0, 90.0, 96.0
    row_h, bar_h, gap = 40.0, 10.0, 2.0
    plot_w = 520.0
    n = len(rows)
    height = top + n * row_h + 78.0
    width = left + plot_w + right

    vals = [base]
    for r in rows:
        vals += [r["%s_lo" % metric_key], r["%s_hi" % metric_key]]
    vmin, vmax = min(vals), max(vals)
    span = (vmax - vmin) or max(abs(base), 1.0) * 0.01
    vmin -= 0.06 * span
    vmax += 0.06 * span

    def x(v):
        return left + (v - vmin) / (vmax - vmin) * plot_w

    s = []
    s.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" '
             'height="%d" viewBox="0 0 %d %d" font-family="system-ui,'
             '-apple-system,Helvetica,Arial,sans-serif">'
             % (width, height, width, height))
    s.append('<rect width="%d" height="%d" fill="%s"/>'
             % (width, height, _SURFACE))
    s.append('<text x="24" y="30" font-size="15" font-weight="600" '
             'fill="%s">Tornado - %s (%s), one-at-a-time</text>'
             % (_INK, _esc(label), _esc(unit)))
    s.append('<text x="24" y="49" font-size="11.5" fill="%s">representative'
             ' depot-only ev20 smart_baseline day - baseline %s %s - all'
             ' ranges ASSUMED-RANGE</text>'
             % (_INK2, fmt % base, _esc(unit)))
    # legend
    s.append('<rect x="24" y="62" width="10" height="10" rx="2" '
             'fill="%s"/>' % _LO_COLOR)
    s.append('<text x="39" y="71" font-size="11" fill="%s">parameter at '
             'LOW end of range</text>' % _INK2)
    s.append('<rect x="230" y="62" width="10" height="10" rx="2" '
             'fill="%s"/>' % _HI_COLOR)
    s.append('<text x="245" y="71" font-size="11" fill="%s">parameter at '
             'HIGH end of range</text>' % _INK2)

    plot_bot = top + n * row_h
    # x grid: 4 ticks (more decimals when the span is tiny, so adjacent
    # tick labels never read as duplicates)
    tick_fmt = "%.2f" if (vmax - vmin) < 2.0 else fmt
    for i in range(5):
        v = vmin + (vmax - vmin) * i / 4.0
        s.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" '
                 'stroke="%s" stroke-width="1"/>'
                 % (x(v), top - 6, x(v), plot_bot, _GRID))
        s.append('<text x="%.1f" y="%.1f" font-size="10.5" fill="%s" '
                 'text-anchor="middle">%s</text>'
                 % (x(v), plot_bot + 16, _INK2, tick_fmt % v))
    all_flat = all(r["%s_lo" % metric_key] == base
                   and r["%s_hi" % metric_key] == base for r in rows)
    if all_flat:
        s.append('<text x="%.1f" y="%.1f" font-size="12.5" fill="%s" '
                 'text-anchor="middle">no one-at-a-time excursion moves '
                 'this metric - every run stays at %s %s</text>'
                 % (left + plot_w / 2, top + n * row_h / 2.0, _INK,
                    fmt % base, _esc(unit)))
    s.append('<text x="%.1f" y="%.1f" font-size="11" fill="%s" '
             'text-anchor="middle">%s (%s)</text>'
             % (left + plot_w / 2, plot_bot + 34, _INK2, _esc(label),
                _esc(unit)))

    for i, r in enumerate(rows):
        yc = top + i * row_h + row_h / 2.0
        name = r["param"]
        lo, hi, pbase, unit_p, _note = harness.RANGES[name]
        s.append('<text x="%.1f" y="%.1f" font-size="12" fill="%s" '
                 'text-anchor="end">%s</text>'
                 % (left - 12, yc - 2, _INK, _esc(name)))
        s.append('<text x="%.1f" y="%.1f" font-size="10" fill="%s" '
                 'text-anchor="end">%g .. %g %s</text>'
                 % (left - 12, yc + 12, _INK2, lo, hi,
                    _esc(unit_p if unit_p != "-" else "")))
        m_lo, m_hi = r["%s_lo" % metric_key], r["%s_hi" % metric_key]
        # two half-height bars anchored at the baseline: handles the
        # same-side case (both excursions raising the metric) honestly
        s.append(_rounded_bar(x(base), x(m_lo), yc - bar_h - gap / 2,
                              bar_h, _LO_COLOR))
        s.append(_rounded_bar(x(base), x(m_hi), yc + gap / 2, bar_h,
                              _HI_COLOR))
        if not all_flat:
            for m_v, ytxt in ((m_lo, yc - bar_h / 2 - gap / 2 + 3.5),
                              (m_hi, yc + bar_h / 2 + gap / 2 + 3.5)):
                anchor = "start" if m_v >= base else "end"
                dx = 5 if m_v >= base else -5
                s.append('<text x="%.1f" y="%.1f" font-size="10" '
                         'fill="%s" text-anchor="%s">%s</text>'
                         % (x(m_v) + dx, ytxt, _INK2, anchor,
                            fmt % m_v))
    # baseline line drawn over bars
    s.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" '
             'stroke-width="1.5" stroke-dasharray="4,3"/>'
             % (x(base), top - 6, x(base), plot_bot, _INK2))
    s.append('<text x="%.1f" y="%.1f" font-size="10.5" fill="%s" '
             'text-anchor="middle">baseline %s</text>'
             % (x(base), top - 12, _INK2, fmt % base))

    foot_y = plot_bot + 56
    s.append('<text x="24" y="%.1f" font-size="10.5" fill="%s">'
             'bsfc_g_per_kwh (190..230) swept on the DIESEL day '
             '(depot-only ev00): %s -&gt; %s %s around baseline %s - '
             'separate axis, see tornado.csv</text>'
             % (foot_y, _INK2, fmt % bsfc["%s_lo" % metric_key],
                fmt % bsfc["%s_hi" % metric_key], _esc(unit),
                fmt % bsfc["%s_base" % metric_key]))
    s.append("</svg>")
    with open(path, "w") as fh:
        fh.write("\n".join(p for p in s if p) + "\n")


def main(out_dir: str = harness.UQ_DIR) -> Dict:
    result = compute()
    write_csv(result, os.path.join(out_dir, "tornado.csv"))
    for key, _l, _u, _f in METRICS:
        write_svg(result, key, os.path.join(out_dir,
                                            "tornado_%s.svg" % key))
    return result


if __name__ == "__main__":
    main()
