"""Bracket table: naive_greedy vs smart_baseline on the three scenarios.

Runs the REPRESENTATIVE day (diesel ev00, depot-only ev20, afdc ev20)
under both charge policies and writes results/policy_bracket.csv plus a
printed table, so the shipped numbers bracket [naive, smart] instead of
resting on the naive policy alone. smart_baseline is a deterministic
rule-based HEURISTIC BASELINE (bracketing, not optimality); see
engine.py. Cost proxy/day = TOU energy + demand/21 workdays (ASSUMED)
+ diesel. Tariff and diesel-price provenance labels are read from the
data files (tariff_sce_tou_ev_9.json, diesel_price_ca_eia.json) and
printed in the CSV comment and table header; the diesel price falls
back to the old ASSUMED $5.00/gal if the EIA data file is absent.

Usage: python3 -m fleetops.compare_policies [--outdir fleetops/results]
"""

from __future__ import annotations

import csv
import os
import sys

from .profiles import ProfileLibrary
from .report import csv_label_comment
from .run_day import (RESULTS, default_sim_config, diesel_price_label,
                      electrify, load_label, load_scenario, run_day)
from .sweep_electrification import WORKDAYS_PER_MONTH

SCENARIOS = [("diesel_ev00", "depot_only", 0),
             ("depot_only_ev20", "depot_only", 20),
             ("afdc_ev20", "afdc", 20)]
POLICIES = ["naive_greedy", "smart_baseline"]

COLUMNS = ["scenario", "policy", "completion_rate", "n_completed", "n_tasks",
           "n_late", "n_stranded", "n_returned_low_soc", "strand_or_abort",
           "on_peak_share_pct", "grid_kwh_day", "tou_energy_usd_day",
           "diesel_usd_day", "total_cost_usd_day_proxy",
           "queue_wait_min_total"]


def bracket_rows(scen_dir=None):
    kw = {} if scen_dir is None else {"scen_dir": scen_dir}
    profiles = ProfileLibrary()
    rows = []
    labels = {}
    for name, chargers, n_ev in SCENARIOS:
        fleet0, schedule, legs, sites, tariff = load_scenario(chargers, **kw)
        fleet = electrify(fleet0, n_ev)
        for policy in POLICIES:
            cfg = default_sim_config(policy)
            sim = run_day(fleet, schedule, legs, sites, tariff, profiles,
                          cfg)
            s = sim.summary()
            labels = {"tariff_label": tariff.status_label(),
                      "diesel_label": diesel_price_label(cfg)}
            total = (s["energy_usd_day"]
                     + s["demand_usd_month"] / WORKDAYS_PER_MONTH
                     + s["diesel_usd_day"])
            on_peak = 0.0
            if s["grid_kwh_day"] > 1e-9:
                on_peak = (100.0 * s["kwh_by_period"].get("on_peak", 0.0)
                           / s["grid_kwh_day"])
            rows.append({
                "scenario": name, "policy": policy,
                "completion_rate": round(s["completion_rate"], 4),
                "n_completed": s["n_completed"], "n_tasks": s["n_tasks"],
                "n_late": s["n_late"],
                "n_stranded": len(s["stranded_trucks"]),
                "n_returned_low_soc": len(s["returned_low_soc_trucks"]),
                "strand_or_abort": (len(s["stranded_trucks"])
                                    + len(s["returned_low_soc_trucks"])),
                "on_peak_share_pct": round(on_peak, 1),
                "grid_kwh_day": round(s["grid_kwh_day"], 1),
                "tou_energy_usd_day": round(s["energy_usd_day"], 2),
                "diesel_usd_day": round(s["diesel_usd_day"], 2),
                "total_cost_usd_day_proxy": round(total, 2),
                "queue_wait_min_total": round(s["queue_wait_min_total"], 1),
            })
    return rows, labels


def main(argv):
    outdir = RESULTS
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--outdir":
            outdir = args.pop(0)
        else:
            raise SystemExit("unknown arg %r" % a)
    label = load_label()
    rows, labels = bracket_rows()
    os.makedirs(outdir, exist_ok=True)
    csv_path = os.path.join(outdir, "policy_bracket.csv")
    with open(csv_path, "w", newline="") as fh:
        fh.write(csv_label_comment(label, **labels) + "\r\n")
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print("POLICY BRACKET (%s scenario; tariff %s; diesel %s)"
          % (label, labels.get("tariff_label", "PLACEHOLDER"),
             labels.get("diesel_label", "ASSUMED")))
    print("%-18s %-15s %11s %6s %13s %8s %12s"
          % ("scenario", "policy", "completion", "late", "strand/abort",
             "on-peak", "$/day proxy"))
    for r in rows:
        print("%-18s %-15s %10.1f%% %6d %13d %7.0f%% %12.2f"
              % (r["scenario"], r["policy"],
                 100.0 * r["completion_rate"], r["n_late"],
                 r["strand_or_abort"], r["on_peak_share_pct"],
                 r["total_cost_usd_day_proxy"]))
    print("wrote %s" % csv_path)


if __name__ == "__main__":
    main(sys.argv[1:])
