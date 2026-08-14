"""Run one representative fleet day and write timeline + summary.

Usage:
  python3 -m fleetops.run_day [--chargers depot_only|afdc] [--ev N]
                              [--policy naive_greedy|smart_baseline]

--ev N electrifies the first N trucks (by id order); default 0 (status
quo diesel fleet). --policy selects the charging policy (default
naive_greedy — the intentionally-simple baseline; smart_baseline is the
rule-based heuristic bracket, see engine.py). Outputs go to
fleetops/results/; naive_greedy keeps the legacy unsuffixed filenames
(backward compatible with previously shipped results), other policies
get a _<policy> suffix so naive results are never overwritten.
"""

from __future__ import annotations

import json
import os
import sys

from .engine import FleetDaySim, SimConfig
from .profiles import ProfileLibrary
from .report import fleet_summary_lines, write_timeline_csv
from .schemas import Truck, load_chargers, load_fleet, load_legs, load_schedule
from .tariff import Tariff

HERE = os.path.dirname(os.path.abspath(__file__))
SCEN = os.path.join(HERE, "examples", "representative")
RESULTS = os.path.join(HERE, "results")
TARIFF_JSON = os.path.join(HERE, "data", "tariff_sce_tou_ev_9.json")
DIESEL_JSON = os.path.join(HERE, "data", "diesel_price_ca_eia.json")


def load_diesel_price(path=DIESEL_JSON):
    """Diesel price fields for SimConfig from the EIA data file.

    Returns a dict of SimConfig kwargs. When the file is present the
    price is REAL-EIA (CA on-highway weekly retail, with as_of survey
    week and source URL). DOCUMENTED FALLBACK: if the file is absent or
    unreadable, returns {} so SimConfig keeps its defaults - the old
    ASSUMED $5.00/gal, labeled ASSUMED in every output.
    """
    try:
        with open(path) as fh:
            doc = json.load(fh)
        return {
            "diesel_usd_per_gal": float(doc["usd_per_gal"]),
            "diesel_price_as_of": str(doc["as_of"]),
            "diesel_price_source": str(doc.get("source", "")),
            "diesel_price_status": str(doc.get("status", "REAL-EIA")),
        }
    except (OSError, ValueError, KeyError):
        return {}


def default_sim_config(policy="naive_greedy", **overrides):
    """SimConfig with the EIA diesel price applied (fallback: ASSUMED $5)."""
    kw = load_diesel_price()
    kw["charge_policy"] = policy
    kw.update(overrides)
    return SimConfig(**kw)


def diesel_price_label(cfg):
    """Short provenance label for the diesel price, for headers/CSVs."""
    if cfg.diesel_price_status.startswith("REAL-EIA"):
        return ("REAL-EIA $%.3f/gal (CA on-highway, week of %s)"
                % (cfg.diesel_usd_per_gal, cfg.diesel_price_as_of))
    return "ASSUMED $%.2f/gal" % cfg.diesel_usd_per_gal


def electrify(fleet, n_ev):
    out = []
    for i, t in enumerate(sorted(fleet, key=lambda t: t.id)):
        if i < n_ev:
            out.append(Truck(id=t.id, powertrain="ev",
                             battery_kwh=t.battery_kwh, depot=t.depot))
        else:
            out.append(Truck(id=t.id, powertrain="diesel",
                             battery_kwh=t.battery_kwh, depot=t.depot))
    return out


def load_label(scen_dir=SCEN):
    """Scenario label from config.json (e.g. "REPRESENTATIVE").

    Falls back to "UNLABELED" so a scenario without a declared label is
    never silently presented as REPRESENTATIVE (or anything else).
    """
    path = os.path.join(scen_dir, "config.json")
    try:
        with open(path) as fh:
            label = json.load(fh).get("label")
    except (OSError, ValueError):
        label = None
    return label if label else "UNLABELED"


def load_scenario(chargers_name="depot_only", scen_dir=SCEN):
    fleet = load_fleet(os.path.join(scen_dir, "fleet.json"))
    schedule = load_schedule(os.path.join(scen_dir, "schedule.json"))
    legs = load_legs(os.path.join(scen_dir, "legs.json"))
    sites = load_chargers(os.path.join(scen_dir,
                                       "chargers_%s.json" % chargers_name))
    tariff = Tariff.from_json(TARIFF_JSON)
    return fleet, schedule, legs, sites, tariff


def run_day(fleet, schedule, legs, sites, tariff, profiles=None, cfg=None):
    sim = FleetDaySim(fleet, schedule, legs, sites, tariff,
                      profiles=profiles, config=cfg or SimConfig())
    sim.run()
    return sim


def policy_tag(policy):
    """Filename suffix: naive_greedy keeps the legacy unsuffixed names."""
    return "" if policy == "naive_greedy" else "_" + policy


def main(argv):
    chargers = "depot_only"
    n_ev = 0
    policy = "naive_greedy"
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--chargers":
            chargers = args.pop(0)
        elif a == "--ev":
            n_ev = int(args.pop(0))
        elif a == "--policy":
            policy = args.pop(0)
        else:
            raise SystemExit("unknown arg %r" % a)
    fleet, schedule, legs, sites, tariff = load_scenario(chargers)
    label = load_label()
    fleet = electrify(fleet, n_ev)
    cfg = default_sim_config(policy)
    profiles = ProfileLibrary()
    sim = run_day(fleet, schedule, legs, sites, tariff, profiles, cfg)
    os.makedirs(RESULTS, exist_ok=True)
    tag = "%s_ev%02d%s" % (chargers, n_ev, policy_tag(policy))
    tl_path = os.path.join(RESULTS, "timeline_%s.csv" % tag)
    write_timeline_csv(sim.timeline_rows(), tl_path, scenario_label=label,
                       tariff_label=tariff.status_label(),
                       diesel_label=diesel_price_label(cfg))
    lines = fleet_summary_lines(sim.summary(), tariff, cfg,
                                scenario_label=label)
    sum_path = os.path.join(RESULTS, "summary_%s.txt" % tag)
    with open(sum_path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print("wrote %s and %s" % (tl_path, sum_path))


if __name__ == "__main__":
    main(sys.argv[1:])
