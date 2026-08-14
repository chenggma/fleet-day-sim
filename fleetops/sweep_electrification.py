"""Sweep electrified fraction 0..100% of the representative fleet.

For each step, the first k of 20 trucks (by id) become EVs; one fleet
day is simulated per point (default: depot-only charging - the drayage
status quo). Emits the cost & completion curve CSV plus an SVG chart.

Cost proxy per day = TOU energy cost/day + demand charge/21 workdays
(ASSUMED 21 workdays/month) + diesel gal * diesel price. Tariff and
diesel-price provenance labels are read from the data files and carried
into the CSV comment and chart titles (diesel falls back to the old
ASSUMED $5.00/gal if data/diesel_price_ca_eia.json is absent); the
shape of the curve, not the absolute dollars, is the product here.

DISPATCH CAVEAT: charging is greedy (immediate when needed) with no
TOU-aware scheduling, so a large share of EV charging lands in the
16:00-21:00 on-peak window and dominates the EV-side TOU cost. The
exact on-peak share is computed per run and printed in the caveats.
A trivial delay-to-off-peak policy would shift most of it; the EV cost
curve shape reflects this dispatch choice, not physics.

The caveat above describes the default charge_policy="naive_greedy".
With --policy smart_baseline the sweep instead uses the rule-based
HEURISTIC BASELINE (opportunity charging, TOU-shifted overnight top-up,
strict 20% reserve with inserted charge stops/detours) so the two
curves bracket [naive, smart]; smart output files carry a
_smart_baseline suffix and never overwrite the naive results.

Usage: python3 -m fleetops.sweep_electrification [--chargers depot_only|afdc]
           [--step 10] [--outdir fleetops/results]
           [--policy naive_greedy|smart_baseline]
"""

from __future__ import annotations

import csv
import os
import sys

from .profiles import ProfileLibrary
from .report import csv_label_comment, fleet_summary_lines, line_chart_svg
from .run_day import (RESULTS, default_sim_config, diesel_price_label,
                      electrify, load_label, load_scenario, run_day)

WORKDAYS_PER_MONTH = 21  # ASSUMED

COLUMNS = ["pct_electrified", "n_ev", "completion_rate", "n_late",
           "n_stranded_or_returned", "grid_kwh_day", "diesel_gal_day",
           "tou_energy_usd_day", "demand_usd_month",
           "diesel_usd_day", "total_cost_usd_day_proxy",
           "queue_wait_min_total"]


def sweep(chargers="depot_only", step_pct=10, outdir=RESULTS,
          scen_dir=None, policy="naive_greedy"):
    kw = {} if scen_dir is None else {"scen_dir": scen_dir}
    fleet0, schedule, legs, sites, tariff = load_scenario(chargers, **kw)
    label = load_label(**kw)
    n = len(fleet0)
    profiles = ProfileLibrary()   # shared cache across points
    rows = []
    caveats = None
    cfg = default_sim_config(policy)
    for pct in range(0, 101, step_pct):
        n_ev = round(pct / 100.0 * n)
        fleet = electrify(fleet0, n_ev)
        sim = run_day(fleet, schedule, legs, sites, tariff, profiles, cfg)
        s = sim.summary()
        total = (s["energy_usd_day"] + s["demand_usd_month"]
                 / WORKDAYS_PER_MONTH + s["diesel_usd_day"])
        rows.append({
            "pct_electrified": pct, "n_ev": n_ev,
            "completion_rate": round(s["completion_rate"], 4),
            "n_late": s["n_late"],
            "n_stranded_or_returned": (len(s["stranded_trucks"])
                                       + len(s["returned_low_soc_trucks"])),
            "grid_kwh_day": round(s["grid_kwh_day"], 1),
            "diesel_gal_day": round(s["diesel_gal"], 2),
            "tou_energy_usd_day": round(s["energy_usd_day"], 2),
            "demand_usd_month": round(s["demand_usd_month"], 2),
            "diesel_usd_day": round(s["diesel_usd_day"], 2),
            "total_cost_usd_day_proxy": round(total, 2),
            "queue_wait_min_total": round(s["queue_wait_min_total"], 1),
        })
        if caveats is None:
            caveats = fleet_summary_lines(s, tariff, cfg,
                                          scenario_label=label)
    os.makedirs(outdir, exist_ok=True)
    # naive_greedy keeps the legacy unsuffixed filenames (backward
    # compatible); other policies get a suffix so naive results survive
    ptag = "" if policy == "naive_greedy" else "_" + policy
    csv_path = os.path.join(outdir, "sweep_electrification_%s%s.csv"
                            % (chargers, ptag))
    tariff_label = tariff.status_label()
    diesel_label = diesel_price_label(cfg)
    with open(csv_path, "w", newline="") as fh:
        fh.write(csv_label_comment(label, tariff_label, diesel_label)
                 + "\r\n")
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    if policy == "smart_baseline":
        cost_title = ("Daily energy cost proxy (tariff %s, diesel %s, "
                      "smart_baseline heuristic charging)"
                      % (tariff_label, diesel_label))
        chart_title = ("Electrification sweep - %s fleet (%s chargers, "
                       "smart_baseline policy)"
                       % (label, chargers.replace("_", " ")))
    else:
        cost_title = ("Daily energy cost proxy (tariff %s, diesel %s, "
                      "greedy non-TOU-aware charging)"
                      % (tariff_label, diesel_label))
        chart_title = ("Electrification sweep - %s fleet (%s chargers)"
                       % (label, chargers.replace("_", " ")))
    svg = line_chart_svg(
        [r["pct_electrified"] for r in rows],
        [{"y": [r["total_cost_usd_day_proxy"] for r in rows],
          "title": cost_title,
          "y_label": "USD/day"},
         {"y": [100.0 * r["completion_rate"] for r in rows],
          "title": "Task completion",
          "y_label": "% of tasks completed"}],
        title=chart_title,
        x_label="% of fleet electrified")
    svg_path = os.path.join(outdir,
                            "sweep_electrification_%s%s.svg"
                            % (chargers, ptag))
    with open(svg_path, "w") as fh:
        fh.write(svg)
    return rows, csv_path, svg_path, caveats


def main(argv):
    chargers, step, outdir, policy = "depot_only", 10, RESULTS, "naive_greedy"
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--chargers":
            chargers = args.pop(0)
        elif a == "--step":
            step = int(args.pop(0))
        elif a == "--outdir":
            outdir = args.pop(0)
        elif a == "--policy":
            policy = args.pop(0)
        else:
            raise SystemExit("unknown arg %r" % a)
    rows, csv_path, svg_path, caveats = sweep(chargers, step, outdir,
                                              policy=policy)
    for r in rows:
        print("%3d%% EV: completion %.1f%%, late %d, cost proxy $%.2f/day"
              % (r["pct_electrified"], 100 * r["completion_rate"],
                 r["n_late"], r["total_cost_usd_day_proxy"]))
    print()
    print("\n".join(caveats))
    print("wrote %s and %s" % (csv_path, svg_path))


if __name__ == "__main__":
    main(sys.argv[1:])
