"""Outputs: per-truck timeline CSV, fleet summary text, SVG line chart.

All writers are deterministic: fixed column order, fixed float
formatting, no timestamps — same inputs give byte-identical files.
"""

from __future__ import annotations

import csv
import io
from typing import Dict, List, Sequence

from .engine import CHARGER_EFF

TIMELINE_COLUMNS = [
    "truck_id", "powertrain", "event", "task_id", "start", "end",
    "origin", "dest", "distance_mi", "profile", "energy_kwh", "fuel_gal",
    "soc_frac_after", "status",
]


def csv_label_comment(scenario_label: str = "REPRESENTATIVE",
                      tariff_label: str = "PLACEHOLDER",
                      diesel_label: str = "ASSUMED") -> str:
    """Leading '#' comment line embedded in every CSV so the caveats
    survive when a partner forwards the CSV alone (readers that choke on
    comments: skip lines starting with '#', e.g. pandas comment='#').

    tariff_label / diesel_label carry the provenance of the dollars in
    the file (e.g. Tariff.status_label() and run_day.diesel_price_label);
    the defaults are the worst-case labels so a caller that forgets to
    pass them can never overclaim.
    """
    return ("# %s scenario; roadload presets UNCALIBRATED; tariff energy "
            "values %s; diesel price %s"
            % (scenario_label, tariff_label, diesel_label))


def _fmt(v) -> str:
    if isinstance(v, float):
        return "%.4f" % v
    return str(v)


def write_timeline_csv(rows: List[dict], path: str,
                       scenario_label: str = "REPRESENTATIVE",
                       tariff_label: str = "PLACEHOLDER",
                       diesel_label: str = "ASSUMED") -> None:
    with open(path, "w", newline="") as fh:
        fh.write(csv_label_comment(scenario_label, tariff_label,
                                   diesel_label) + "\r\n")
        w = csv.writer(fh)
        w.writerow(TIMELINE_COLUMNS)
        for r in rows:
            w.writerow([_fmt(r.get(c, "")) for c in TIMELINE_COLUMNS])


def timeline_csv_bytes(rows: List[dict],
                       scenario_label: str = "REPRESENTATIVE",
                       tariff_label: str = "PLACEHOLDER",
                       diesel_label: str = "ASSUMED") -> bytes:
    buf = io.StringIO()
    buf.write(csv_label_comment(scenario_label, tariff_label,
                                diesel_label) + "\r\n")
    w = csv.writer(buf)
    w.writerow(TIMELINE_COLUMNS)
    for r in rows:
        w.writerow([_fmt(r.get(c, "")) for c in TIMELINE_COLUMNS])
    return buf.getvalue().encode()


def _short_status(status: str) -> str:
    """First clause of a value's status string (label, not the citation)."""
    return status.split(" - ")[0].split(" (")[0] if status else "UNLABELED"


def _diesel_line(s: dict, cfg) -> str:
    """Diesel cost line; the price always carries its provenance label."""
    if cfg.diesel_price_status.startswith("REAL-EIA"):
        return ("diesel cost: $%.2f/day at diesel $%.2f/gal (EIA CA "
                "on-highway, week of %s) [REAL-EIA]"
                % (s["diesel_usd_day"], cfg.diesel_usd_per_gal,
                   cfg.diesel_price_as_of))
    return ("diesel cost: $%.2f/day at $%.2f/gal (ASSUMED price, not a "
            "quote)" % (s["diesel_usd_day"], cfg.diesel_usd_per_gal))


def fleet_summary_lines(summary: dict, tariff, cfg,
                        scenario_label: str = "REPRESENTATIVE") -> List[str]:
    """Human-readable fleet summary with mandatory caveats.

    scenario_label comes from the scenario's config.json "label" field
    (REPRESENTATIVE for the shipped scenario); pass the customer label
    when running real schedules so outputs are never mislabeled.
    """
    s = summary
    lines = [
        "FLEET DAY SUMMARY (%s scenario; roadload presets "
        "UNCALIBRATED)" % scenario_label,
        "trucks: %d (%d EV) | tasks: %d | completed: %d (%.1f%%) | late: %d"
        % (s["n_trucks"], s["n_ev"], s["n_tasks"], s["n_completed"],
           100.0 * s["completion_rate"], s["n_late"]),
        "battery kWh driven: %.1f | recharged: %.1f | grid kWh: %.1f | "
        "diesel gal: %.2f"
        % (s["battery_kwh_driven"], s["battery_kwh_charged"],
           s["grid_kwh_day"], s["diesel_gal"]),
        "TOU energy cost: $%.2f/day (%s)"
        % (s["energy_usd_day"],
           ", ".join("%s %.1f kWh" % (k, v)
                     for k, v in sorted(s["kwh_by_period"].items()))
           or "no charging"),
        "demand charge: $%.2f/month (facilities-related, monthly max kW; "
        "%s)" % (s["demand_usd_month"],
                 _short_status(tariff.demand.get("status", ""))),
        _diesel_line(s, cfg),
        "charger queue wait: %.1f min total, %.1f min worst truck"
        % (s["queue_wait_min_total"], s["queue_wait_min_max_truck"]),
    ]
    # Print the effective date once: skip the suffix when the status
    # label (e.g. "REAL-TRANSCRIBED (... eff 2026-06-01)") already
    # carries it, so provenance is stated exactly once per line.
    status = tariff.status_label()
    eff = (" effective %s" % tariff.as_of
           if tariff.as_of and tariff.as_of not in status else "")
    lines.append("tariff: %s [%s]%s" % (tariff.name, status, eff))
    if s["stranded_trucks"]:
        lines.append("STRANDED trucks: %s" % ",".join(s["stranded_trucks"]))
    if s["returned_low_soc_trucks"]:
        lines.append("returned low-SOC (tasks aborted): %s"
                     % ",".join(s["returned_low_soc_trucks"]))
    if s.get("horizon_incomplete_trucks"):
        lines.append("INCOMPLETE at simulation horizon (charge/queue cut "
                     "short at %.0f h): %s"
                     % (cfg.max_time_min / 60.0,
                        ",".join(s["horizon_incomplete_trucks"])))
    notes = tariff.placeholder_notes()
    if notes:
        lines.append("TARIFF CAVEAT - unverified values in %s:" % tariff.name)
        for n in notes:
            lines.append("  " + n)
    if s["grid_kwh_day"] > 1e-9:
        on_peak_kwh = s["kwh_by_period"].get("on_peak", 0.0)
        policy = getattr(cfg, "charge_policy", "naive_greedy")
        if policy == "smart_baseline":
            lines.append("DISPATCH CAVEAT - charge_policy=smart_baseline: a "
                         "deterministic rule-based HEURISTIC BASELINE "
                         "(opportunity charging below 80%% SOC in task "
                         "gaps/depot dwells, overnight top-up shifted out "
                         "of the on-peak window, strict 20%% reserve with "
                         "inserted charge stops incl. detours); on-peak "
                         "share of grid energy: %.1f%%. Its role is "
                         "bracketing [naive, smart], not optimality; a "
                         "real optimizer should beat it."
                         % (100.0 * on_peak_kwh / s["grid_kwh_day"]))
        else:
            lines.append("DISPATCH CAVEAT - charging is greedy (immediate "
                         "when needed), no TOU-aware scheduling; on-peak "
                         "share of grid energy: %.1f%%. The EV-side cost "
                         "reflects this dispatch choice, not physics."
                         % (100.0 * on_peak_kwh / s["grid_kwh_day"]))
    reserve_frac = cfg.reserve_soc_frac
    if getattr(cfg, "charge_policy", "naive_greedy") == "smart_baseline":
        reserve_frac = cfg.smart_reserve_soc_frac
    lines.append("charger efficiency %.0f%% and SOC policy "
                 "(reserve %.0f%%, target %.0f%%) are ASSUMED."
                 % (100.0 * CHARGER_EFF, reserve_frac * 100,
                    cfg.target_soc_frac * 100))
    return lines


# --- SVG line chart (stdlib, deterministic) ---------------------------------
# Palette: validated default dataviz palette (light mode) - series colors
# #2a78d6 (blue) / #eb6834 (orange), ink #0b0b0b / #52514e, surface #fcfcfb.
# Two measures of different scale go in two stacked panels sharing the x
# axis (never a dual-axis chart).

_INK = "#0b0b0b"
_INK2 = "#52514e"
_GRID = "#e8e7e4"
_SURF = "#fcfcfb"
_SERIES = ["#2a78d6", "#eb6834"]


def _panel(x_vals, y_vals, color, title, y_label, ox, oy, w, h, x_label=None):
    """One panel; returns SVG fragment. Y axis from 0 (or data min) to max."""
    lo = min(0.0, min(y_vals))
    hi = max(y_vals)
    if hi - lo < 1e-9:
        hi = lo + 1.0
    hi *= 1.08
    x0, x1 = min(x_vals), max(x_vals)
    if x1 - x0 < 1e-9:
        x1 = x0 + 1.0

    def sx(x):
        return ox + (x - x0) / (x1 - x0) * w

    def sy(y):
        return oy + h - (y - lo) / (hi - lo) * h

    parts = ["<g>"]
    parts.append('<text x="%.1f" y="%.1f" fill="%s" font-size="13" '
                 'font-weight="600">%s</text>' % (ox, oy - 10, _INK, title))
    # gridlines + y ticks (4)
    for i in range(5):
        yv = lo + (hi - lo) * i / 4.0
        yy = sy(yv)
        parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" '
                     'stroke="%s" stroke-width="1"/>'
                     % (ox, yy, ox + w, yy, _GRID))
        parts.append('<text x="%.1f" y="%.1f" fill="%s" font-size="10" '
                     'text-anchor="end">%s</text>'
                     % (ox - 6, yy + 3, _INK2, _fmt_tick(yv)))
    # x ticks
    for xv in x_vals:
        xx = sx(xv)
        parts.append('<text x="%.1f" y="%.1f" fill="%s" font-size="10" '
                     'text-anchor="middle">%g</text>'
                     % (xx, oy + h + 14, _INK2, xv))
    if x_label:
        parts.append('<text x="%.1f" y="%.1f" fill="%s" font-size="11" '
                     'text-anchor="middle">%s</text>'
                     % (ox + w / 2, oy + h + 30, _INK2, x_label))
    parts.append('<text x="%.1f" y="%.1f" fill="%s" font-size="11" '
                 'transform="rotate(-90 %.1f %.1f)" text-anchor="middle">'
                 '%s</text>'
                 % (ox - 42, oy + h / 2, _INK2, ox - 42, oy + h / 2, y_label))
    pts = " ".join("%.1f,%.1f" % (sx(x), sy(y))
                   for x, y in zip(x_vals, y_vals))
    parts.append('<polyline points="%s" fill="none" stroke="%s" '
                 'stroke-width="2" stroke-linejoin="round"/>' % (pts, color))
    for x, y in zip(x_vals, y_vals):
        parts.append('<circle cx="%.1f" cy="%.1f" r="4" fill="%s" '
                     'stroke="%s" stroke-width="2"/>'
                     % (sx(x), sy(y), color, _SURF))
    parts.append("</g>")
    return "".join(parts)


def _fmt_tick(v: float) -> str:
    if abs(v) >= 1000:
        return "%.0f" % v
    if abs(v) >= 10:
        return "%.0f" % v
    return "%.1f" % v


def line_chart_svg(x_vals: Sequence[float],
                   panels: List[dict],
                   title: str, x_label: str) -> str:
    """Stacked single-series panels sharing an x axis.

    panels: [{"y": [...], "title": str, "y_label": str}, ...] (<=2)
    """
    pw, ph = 560, 170
    ox = 90
    top = 56
    gap = 64
    height = top + len(panels) * (ph + gap)
    width = ox + pw + 30
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
           'viewBox="0 0 %d %d" font-family="Helvetica,Arial,sans-serif">'
           % (width, height, width, height)]
    out.append('<rect width="%d" height="%d" fill="%s"/>'
               % (width, height, _SURF))
    out.append('<text x="%d" y="28" fill="%s" font-size="16" '
               'font-weight="700">%s</text>' % (ox, _INK, title))
    for i, p in enumerate(panels):
        oy = top + i * (ph + gap)
        is_last = i == len(panels) - 1
        out.append(_panel(list(x_vals), list(p["y"]), _SERIES[i % 2],
                          p["title"], p["y_label"], ox, oy, pw, ph,
                          x_label=x_label if is_last else None))
    out.append("</svg>")
    return "".join(out)
