"""Marginal value of each candidate charger site.

Baseline = depot-only charging with the fleet fully electrified (the
regime where en-route charging matters; override with --ev). Each
candidate site from the AFDC scenario is added to the baseline alone,
and the sweep reports the marginal change in completion, lateness, cost,
and queue wait versus baseline. Candidate existence and plug counts are
REAL AFDC stations (see data/PROVENANCE.md); per-plug kW is ASSUMED.

--policy selects the charging policy (default naive_greedy, the
intentionally-simple baseline; smart_baseline is the rule-based
HEURISTIC bracket — see engine.py). smart output files carry a
_smart_baseline suffix and never overwrite the naive results.

Usage: python3 -m fleetops.sweep_sites [--ev N] [--outdir fleetops/results]
           [--policy naive_greedy|smart_baseline]
"""

from __future__ import annotations

import csv
import os
import sys

from .profiles import ProfileLibrary
from .report import csv_label_comment, fleet_summary_lines
from .run_day import (RESULTS, default_sim_config, diesel_price_label,
                      electrify, load_label, load_scenario, run_day)
from .sweep_electrification import WORKDAYS_PER_MONTH

COLUMNS = ["scenario", "site_id", "site_location", "n_plugs",
           "completion_rate", "n_late", "n_stranded_or_returned",
           "total_cost_usd_day_proxy", "queue_wait_min_total",
           "delta_completion_pp", "delta_late", "delta_cost_usd_day",
           "delta_queue_wait_min"]


def _run(fleet, schedule, legs, sites, tariff, profiles, cfg):
    sim = run_day(fleet, schedule, legs, sites, tariff, profiles, cfg)
    s = sim.summary()
    total = (s["energy_usd_day"] + s["demand_usd_month"] / WORKDAYS_PER_MONTH
             + s["diesel_usd_day"])
    return s, total


def sweep(n_ev=None, outdir=RESULTS, scen_dir=None, policy="naive_greedy"):
    kw = {} if scen_dir is None else {"scen_dir": scen_dir}
    fleet0, schedule, legs, base_sites, tariff = load_scenario(
        "depot_only", **kw)
    label = load_label(**kw)
    _, _, _, afdc_sites, _ = load_scenario("afdc", **kw)
    if n_ev is None:
        n_ev = len(fleet0)
    fleet = electrify(fleet0, n_ev)
    profiles = ProfileLibrary()
    cfg = default_sim_config(policy)
    candidates = [s for s in afdc_sites
                  if s.site_id not in {b.site_id for b in base_sites}]
    base_s, base_total = _run(fleet, schedule, legs, base_sites, tariff,
                              profiles, cfg)
    rows = [{
        "scenario": "baseline_depot_only", "site_id": "", "site_location": "",
        "n_plugs": "",
        "completion_rate": round(base_s["completion_rate"], 4),
        "n_late": base_s["n_late"],
        "n_stranded_or_returned": (len(base_s["stranded_trucks"])
                                   + len(base_s["returned_low_soc_trucks"])),
        "total_cost_usd_day_proxy": round(base_total, 2),
        "queue_wait_min_total": round(base_s["queue_wait_min_total"], 1),
        "delta_completion_pp": 0.0, "delta_late": 0,
        "delta_cost_usd_day": 0.0, "delta_queue_wait_min": 0.0}]
    for cand in candidates:
        s, total = _run(fleet, schedule, legs, base_sites + [cand], tariff,
                        profiles, cfg)
        rows.append({
            "scenario": "baseline+%s" % cand.site_id,
            "site_id": cand.site_id, "site_location": cand.location,
            "n_plugs": cand.n_plugs,
            "completion_rate": round(s["completion_rate"], 4),
            "n_late": s["n_late"],
            "n_stranded_or_returned": (len(s["stranded_trucks"])
                                       + len(s["returned_low_soc_trucks"])),
            "total_cost_usd_day_proxy": round(total, 2),
            "queue_wait_min_total": round(s["queue_wait_min_total"], 1),
            "delta_completion_pp": round(100.0 * (s["completion_rate"]
                                                  - base_s["completion_rate"]),
                                         2),
            "delta_late": s["n_late"] - base_s["n_late"],
            "delta_cost_usd_day": round(total - base_total, 2),
            "delta_queue_wait_min": round(s["queue_wait_min_total"]
                                          - base_s["queue_wait_min_total"],
                                          1)})
    os.makedirs(outdir, exist_ok=True)
    # naive_greedy keeps the legacy unsuffixed filename (backward
    # compatible); other policies get a suffix so naive results survive
    ptag = "" if policy == "naive_greedy" else "_" + policy
    csv_path = os.path.join(outdir, "sweep_sites_ev%02d%s.csv"
                            % (n_ev, ptag))
    with open(csv_path, "w", newline="") as fh:
        fh.write(csv_label_comment(label, tariff.status_label(),
                                   diesel_price_label(cfg)) + "\r\n")
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    caveats = fleet_summary_lines(base_s, tariff, cfg,
                                  scenario_label=label)
    return rows, csv_path, caveats


def main(argv):
    n_ev, outdir, policy = None, RESULTS, "naive_greedy"
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--ev":
            n_ev = int(args.pop(0))
        elif a == "--outdir":
            outdir = args.pop(0)
        elif a == "--policy":
            policy = args.pop(0)
        else:
            raise SystemExit("unknown arg %r" % a)
    rows, csv_path, caveats = sweep(n_ev, outdir, policy=policy)
    for r in rows:
        print("%-28s completion %.1f%% (%+.1f pp), late %s (%+d), "
              "cost $%.2f (%+.2f), queue %.1f min (%+.1f)"
              % (r["scenario"], 100 * r["completion_rate"],
                 r["delta_completion_pp"], r["n_late"], r["delta_late"],
                 r["total_cost_usd_day_proxy"], r["delta_cost_usd_day"],
                 r["queue_wait_min_total"], r["delta_queue_wait_min"]))
    print()
    print("\n".join(caveats))
    print("wrote %s" % csv_path)


if __name__ == "__main__":
    main(sys.argv[1:])
