#!/usr/bin/env python3
"""Regenerate every figure in figures/ from committed result files.

    python3 figures/make_figures.py

Inputs (all committed, all produced by scripts in this repository):
  fleetops/uq/tornado.csv          one-at-a-time sensitivity
  fleetops/uq/band.csv             200-sample joint parameter band
  fleetops/uq/leg_crosscheck.csv   roadload vs NREL FASTSim, per driven leg
  fleetops/results/sweep_electrification_*.csv   cost vs EV share

Requires matplotlib (requirements-figures.txt). The simulator itself runs on
the standard library alone.
"""
from __future__ import annotations

import csv
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "figures")
UQ = os.path.join(REPO, "fleetops", "uq")
RESULTS = os.path.join(REPO, "fleetops", "results")

BASE_COST = 3744.42      # anchor day $/day, from UQ.md
BASE_GRID = 13774.8      # anchor day grid kWh/day


def read_csv(path):
    """Read a CSV whose header may be preceded by '#' provenance lines."""
    with open(path, newline="") as f:
        lines = [ln for ln in f if not ln.startswith("#")]
    return list(csv.DictReader(lines))


def pct(sorted_vals, p):
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


# --------------------------------------------------------------------------
# Figure 1 -- what the day's cost is actually sensitive to
# --------------------------------------------------------------------------

def fig_tornado():
    # The diesel-day row (bsfc) swings around a different baseline on a
    # different axis, so it is not rankable against these and is left out.
    rows = [r for r in read_csv(os.path.join(UQ, "tornado.csv"))
            if r.get("day", "").endswith("ev20")]
    rows.sort(key=lambda r: abs(float(r["cost_usd_day_swing"])))
    names = [r["param"] for r in rows]
    swings = [float(r["cost_usd_day_swing"]) for r in rows]
    y = list(range(len(names)))

    fig, ax = plt.subplots(figsize=(10.5, 5.6))
    colours = ["#b03a2e" if s > 0 else "#2c6ea8" for s in swings]
    ax.barh(y, swings, color=colours, height=0.66)
    for i, s in enumerate(swings):
        ax.text(s + (34 if s > 0 else -34), i, "%+.0f" % s, va="center",
                ha="left" if s > 0 else "right", fontsize=9)
    ax.axvline(0, color="#222", lw=1)
    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=10)
    ax.set_xlabel("Change in fleet-day cost across the parameter's assumed "
                  "range  ($/day)")
    ax.set_xlim(min(swings) * 1.35, max(swings) * 1.35)
    ax.grid(axis="x", alpha=0.25)
    fig.suptitle(
        "Vehicle mass dominates the cost of an electric drayage day\n"
        "One-at-a-time swings around a $%.0f/day anchor -- every range is "
        "ASSUMED, not measured" % BASE_COST, fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.90))
    path = os.path.join(OUT, "fig1_cost_tornado.png")
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path


# --------------------------------------------------------------------------
# Figure 2 -- the joint band, and the metric that refuses to move
# --------------------------------------------------------------------------

def fig_band():
    rows = read_csv(os.path.join(UQ, "band.csv"))
    cost = sorted(float(r["cost_usd_day"]) for r in rows)
    grid = sorted(float(r["grid_kwh_day"]) for r in rows)
    comp = [float(r["completion_pct"]) for r in rows]

    fig, axes = plt.subplots(1, 3, figsize=(14.5, 4.8))
    stats = {}
    for ax, vals, base, label, unit in (
            (axes[0], cost, BASE_COST, "Fleet-day cost", "$/day"),
            (axes[1], grid, BASE_GRID, "Grid energy", "kWh/day")):
        p10, p50, p90 = pct(vals, .10), pct(vals, .50), pct(vals, .90)
        ax.hist(vals, bins=26, color="#8ba7c4", edgecolor="white")
        for v, c, ls, lab in ((p10, "#333", "--", "P10"),
                              (p50, "#333", "-", "P50"),
                              (p90, "#333", "--", "P90")):
            ax.axvline(v, color=c, ls=ls, lw=1.4)
            ax.text(v, ax.get_ylim()[1] * 0.97, lab, rotation=90, fontsize=8,
                    va="top", ha="right", color="#333")
        ax.axvline(base, color="#b03a2e", lw=2)
        ax.text(base, ax.get_ylim()[1] * 0.55, " anchor", fontsize=9,
                color="#b03a2e")
        ax.set_title("%s\nP10-P90  %.0f - %.0f %s" % (label, p10, p90, unit),
                     fontsize=10.5)
        ax.set_xlabel(unit)
        stats[label] = {"p10": p10, "p50": p50, "p90": p90, "anchor": base}
    axes[0].set_ylabel("Samples (of 200)")

    ax = axes[2]
    ax.hist(comp, bins=[99.0, 99.5, 100.0, 100.5], color="#2c7a4b",
            edgecolor="white")
    ax.set_xlim(98.5, 101)
    ax.set_title("Task completion\nP10 = P50 = P90 = 100%", fontsize=10.5)
    ax.set_xlabel("% of tasks completed")
    ax.text(0.06, 0.55,
            "every one of the 200\nparameter draws still\ncompletes the day",
            transform=ax.transAxes, ha="left", fontsize=9.5, color="#245c39")
    stats["Completion"] = {"p10": pct(sorted(comp), .10),
                           "p50": pct(sorted(comp), .50),
                           "p90": pct(sorted(comp), .90), "anchor": 100.0}

    fig.suptitle(
        "200 joint draws over the assumed parameter ranges: cost swings 60%, "
        "service does not move\n"
        "Latin-hypercube-lite, seed 20260725, uniform marginals -- these "
        "bands quantify the uncalibrated presets, they do not remove them",
        fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.86))
    path = os.path.join(OUT, "fig2_parameter_band.png")
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path, stats


# --------------------------------------------------------------------------
# Figure 3 -- checking the energy model against an independent one
# --------------------------------------------------------------------------

def fig_fastsim():
    rows = read_csv(os.path.join(UQ, "leg_crosscheck.csv"))
    rows.sort(key=lambda r: float(r["delta_pct"]))
    labels = ["%s\n%s mi" % (r["profile"], r["distance_mi"]) for r in rows]
    deltas = [float(r["delta_pct"]) for r in rows]
    x = list(range(len(rows)))

    fig, ax = plt.subplots(figsize=(12.5, 5.8))
    ax.bar(x, deltas, color="#b03a2e", width=0.62)
    for i, d in enumerate(deltas):
        ax.text(i, d + 0.9, "%+.1f%%" % d, ha="center", fontsize=8.5)
    ax.axhline(0, color="#222", lw=1)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8, rotation=20, ha="right")
    ax.set_ylabel("roadload vs FASTSim, per driven leg  (%)")
    ax.set_ylim(0, max(deltas) * 1.22)
    ax.grid(axis="y", alpha=0.25)

    med = sorted(abs(d) for d in deltas)[len(deltas) // 2]
    ax.annotate(
        "Every leg is positive: the bias is one-signed.\n"
        "median |delta| %.1f%%, worst %.1f%% on the stop-heavy parcel cycle.\n"
        "Downstream cost and energy read HIGH by this much." % (
            med, max(deltas)),
        xy=(0.02, 0.93), xycoords="axes fraction", fontsize=10, va="top",
        bbox=dict(boxstyle="round,pad=0.45", fc="#fdf3f1", ec="#b03a2e"))

    fig.suptitle(
        "The energy model reads high against NREL FASTSim, and always in the "
        "same direction\n"
        "Same tiled drive cycle, same Class-8 EV recipe, independent "
        "implementation", fontsize=12.5)
    fig.tight_layout(rect=(0, 0, 1, 0.89))
    path = os.path.join(OUT, "fig3_fastsim_crosscheck.png")
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path, {"median_abs_delta_pct": med, "max_delta_pct": max(deltas),
                  "all_positive": all(d > 0 for d in deltas),
                  "n_legs": len(deltas)}


# --------------------------------------------------------------------------
# Figure 4 -- cost against how much of the fleet is electric
# --------------------------------------------------------------------------

SWEEPS = [
    ("depot_only_smart_baseline", "Depot charging only", "#2c6ea8", "-"),
    ("afdc_smart_baseline", "Depot + public DCFC sites", "#2c7a4b", "--"),
]


def fig_sweep():
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(13, 5.2))
    for tag, label, colour, ls in SWEEPS:
        path = os.path.join(RESULTS, "sweep_electrification_%s.csv" % tag)
        if not os.path.exists(path):
            continue
        rows = read_csv(path)
        rows.sort(key=lambda r: float(r["pct_electrified"]))
        xs = [float(r["pct_electrified"]) for r in rows]
        ax.plot(xs, [float(r["total_cost_usd_day_proxy"]) for r in rows],
                ls, color=colour, lw=2.1, marker="o", ms=4.5, label=label)
        ax2.plot(xs, [float(r["completion_rate"]) * 100 for r in rows],
                 ls, color=colour, lw=2.1, marker="o", ms=4.5, label=label)

    ax.set_xlabel("Share of the 20-truck fleet electrified (%)")
    ax.set_ylabel("Total cost proxy  ($/day)")
    ax.set_title("Cost", fontsize=11)
    ax.grid(alpha=0.25)
    ax.legend(fontsize=9)

    ax2.set_xlabel("Share of the 20-truck fleet electrified (%)")
    ax2.set_ylabel("Tasks completed (%)")
    ax2.set_title("Service", fontsize=11)
    ax2.set_ylim(-3, 105)
    ax2.grid(alpha=0.25)
    ax2.legend(fontsize=9)

    fig.suptitle(
        "Electrifying the representative drayage day: where cost goes and "
        "whether the work still gets done\n"
        "REPRESENTATIVE 20-truck scenario, smart charging policy, SCE "
        "TOU-EV-9 energy rates transcribed from the CPUC-filed schedule",
        fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.87))
    path = os.path.join(OUT, "fig4_electrification_sweep.png")
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return path


def main():
    os.makedirs(OUT, exist_ok=True)
    written = [fig_tornado()]
    p2, band = fig_band()
    p3, cross = fig_fastsim()
    written += [p2, p3, fig_sweep()]

    facts = {"band": band, "fastsim_crosscheck": cross}
    fpath = os.path.join(OUT, "figure_facts.json")
    with open(fpath, "w") as f:
        json.dump(facts, f, indent=2, sort_keys=True)
    written.append(fpath)

    for p in written:
        print("wrote", os.path.relpath(p, REPO))


if __name__ == "__main__":
    main()
