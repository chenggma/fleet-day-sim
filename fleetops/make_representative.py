"""Generate the REPRESENTATIVE LA-County drayage scenario (NOT customer data).

20 trucks, 3-5 port-to-warehouse round trips/day each, time windows within
05:00-19:00, one-way distances 15-45 mi. Seeded RNG only; the same seed
produces byte-identical JSON files.

Real inputs used (cited in the emitted config.json):
  - I-710 freeway leg times by departure hour come from Demo C:
    demos/demo_c_pems/results/corridor_energy.csv (official Caltrans PeMS
    D7, June 2-4 2026), averaged over the three days and the two half-hour
    bins per hour, per direction (N = port->warehouse, S = return).
  - Speed profiles are the Demo B normalized real cycles; durations of
    non-freeway legs are distance / mean-moving-speed of the mapped cycle.
  - The AFDC charger scenario uses real stations from the USDOT/BTS mirror
    of the AFDC station database (see data/PROVENANCE.md); per-plug kW is
    not in that dataset and is ASSUMED.

Usage: python3 -m fleetops.make_representative [seed] [outdir]
"""

from __future__ import annotations

import csv
import json
import os
import random
import sys

from .profiles import ProfileLibrary, METERS_PER_MILE
from .schemas import fmt_hhmm

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CORRIDOR_CSV = os.path.join(REPO, "demos", "demo_c_pems", "results",
                            "corridor_energy.csv")
DEFAULT_OUTDIR = os.path.join(HERE, "examples", "representative")

DEPOT = "DEPOT_CARSON"
PORT = "PORT_LB"
WH_I710 = "WH_I710_COMMERCE"     # north end of the Demo C I-710 corridor
WH_NEAR = "WH_GARDENA_15"
WH_MID = "WH_VERNON_32"
WH_FAR = "WH_VALENCIA_45"

# (name, one-way mi from port, leg class) - REPRESENTATIVE distances
WAREHOUSES = [
    (WH_I710, None, "freeway_i710"),   # distance from Demo C corridor
    (WH_NEAR, 15.0, "delivery"),
    (WH_MID, 32.0, "delivery"),
    (WH_FAR, 45.0, "highway"),
]
# leg class -> Demo B normalized profile (mapping documented in README)
PROFILE_OF = {"port": "drayage_composite",
              "delivery": "baltimore_parcel_delivery",
              "highway": "hhddt_cruise",
              "freeway_i710": "hhddt_cruise"}
# REPRESENTATIVE road distance from each warehouse back to the depot
WH_TO_DEPOT_MI = {WH_I710: 16.0, WH_NEAR: 12.0, WH_MID: 18.0, WH_FAR: 40.0}
DEPOT_TO_PORT_MI = 8.0


def mean_moving_speed_mph(lib: ProfileLibrary, profile: str) -> float:
    sp = lib.speeds(profile)
    dist_mi = sum(sp) / METERS_PER_MILE
    hours = len(sp) / 3600.0
    return dist_mi / hours


def i710_legs():
    """(N_hour->(dist,dur), S_hour->(dist,dur), fallbacks) from Demo C."""
    with open(CORRIDOR_CSV) as fh:
        rows = list(csv.DictReader(fh))
    acc = {}
    for r in rows:
        hour = int(r["depart_time"].split(":")[0])
        key = (r["direction"], hour)
        acc.setdefault(key, []).append((float(r["distance_mi"]),
                                        float(r["travel_time_min"])))
    out = {"N": {}, "S": {}}
    for (d, hour), vals in acc.items():
        dist = sum(v[0] for v in vals) / len(vals)
        dur = sum(v[1] for v in vals) / len(vals)
        out[d][hour] = (round(dist, 2), round(dur, 2))
    fb = {}
    for d in ("N", "S"):
        alld = list(out[d].values())
        fb[d] = (round(sum(v[0] for v in alld) / len(alld), 2),
                 round(sum(v[1] for v in alld) / len(alld), 2))
    return out["N"], out["S"], fb


def build_legs(lib: ProfileLibrary):
    legs = []

    def add(o, d, dist, cls, hour="*", dur=None):
        prof = PROFILE_OF[cls]
        if dur is None:
            dur = round(dist / mean_moving_speed_mph(lib, prof) * 60.0, 1)
        legs.append({"origin": o, "dest": d, "hour": hour,
                     "distance_mi": round(dist, 2), "duration_min": dur,
                     "profile": prof})

    add(DEPOT, PORT, DEPOT_TO_PORT_MI, "port")
    add(PORT, DEPOT, DEPOT_TO_PORT_MI, "port")
    n_by_hour, s_by_hour, fb = i710_legs()
    for hour, (dist, dur) in sorted(n_by_hour.items()):
        add(PORT, WH_I710, dist, "freeway_i710", hour=hour, dur=dur)
    add(PORT, WH_I710, fb["N"][0], "freeway_i710", dur=fb["N"][1])
    for hour, (dist, dur) in sorted(s_by_hour.items()):
        add(WH_I710, PORT, dist, "freeway_i710", hour=hour, dur=dur)
    add(WH_I710, PORT, fb["S"][0], "freeway_i710", dur=fb["S"][1])
    for name, dist, cls in WAREHOUSES:
        if name == WH_I710:
            continue
        add(PORT, name, dist, cls)
        add(name, PORT, dist, cls)
    for name, dist in sorted(WH_TO_DEPOT_MI.items()):
        add(name, DEPOT, dist, "port")
    return legs


def leg_duration(legs, o, d, depart_min):
    hour = int(depart_min // 60) % 24
    best = None
    for e in legs:
        if e["origin"] == o and e["dest"] == d:
            if e["hour"] == hour:
                return e["duration_min"]
            if e["hour"] == "*":
                best = e["duration_min"]
    if best is None:
        raise KeyError((o, d))
    return best


def build_schedule(rng: random.Random, legs):
    tasks_by_truck = {}
    day_end = 19 * 60.0
    for i in range(20):
        tid = "T%02d" % (i + 1)
        start = 5 * 60.0 + rng.randrange(0, 25) * 5   # 05:00-07:00
        wh = WAREHOUSES[rng.choice([0, 0, 0, 1, 2, 3])][0]
        want_trips = rng.randint(3, 5)
        tasks = []
        t = start
        seq = 0

        def add_task(o, d, service, slack):
            nonlocal t, seq
            seq += 1
            dur = leg_duration(legs, o, d, t)
            arrive = t + dur
            tasks.append({
                "task_id": "%s-%02d" % (tid, seq), "origin": o, "dest": d,
                "earliest_start": fmt_hhmm(t),
                "latest_end": fmt_hhmm(arrive + slack),
                "service_min": float(service)})
            t = arrive + service

        add_task(DEPOT, PORT, rng.randint(35, 50), rng.randint(25, 50))
        trips = 0
        while trips < want_trips:
            dur_out = leg_duration(legs, PORT, wh, t)
            svc_out = rng.randint(20, 35)
            dur_back = leg_duration(legs, wh, PORT, t + dur_out + svc_out)
            svc_back = rng.randint(10, 20)
            planned_back = t + dur_out + svc_out + dur_back
            if trips >= 3 and planned_back > day_end - 60.0:
                break
            if planned_back > day_end + 45.0:
                break
            add_task(PORT, wh, svc_out, rng.randint(25, 50))
            add_task(wh, PORT, svc_back, rng.randint(25, 50))
            trips += 1
        add_task(PORT, DEPOT, 0, rng.randint(30, 60))
        tasks_by_truck[tid] = tasks
    return tasks_by_truck


def afdc_charger_sites():
    """Real MD/HD-capable public DCFC stations near the scenario locations.

    Existence, names, and DC-fast plug counts are REAL (AFDC via USDOT/BTS
    mirror, see data/PROVENANCE.md). The mapping of a street address to a
    model location label is a modeling judgment; kw_per_plug is ASSUMED
    (the AFDC schema has no per-plug power field).
    """
    path = os.path.join(HERE, "data", "afdc_ca_dcfc_mdhd.geojson")
    with open(path) as fh:
        doc = json.load(fh)
    by_id = {f["properties"]["id"]: f["properties"] for f in doc["features"]}
    mapping = [
        (347225, PORT, "WattEV - Port of Long Beach (Pier A)"),
        (347220, WH_NEAR, "WattEV - Gardena"),
        (347229, WH_MID, "WattEV - Vernon (Bandini Blvd)"),
        (445974, WH_I710, "Tom's Truck Center Charging Corridor "
                          "(Santa Fe Springs, mapped to the I-710 "
                          "warehouse node)"),
    ]
    sites = []
    for afdc_id, loc, note in mapping:
        p = by_id[afdc_id]
        sites.append({
            "site_id": "AFDC_%d" % afdc_id,
            "location": loc,
            "n_plugs": int(p["ev_dc_fast_num"]),
            "kw_per_plug": 240.0,
            "afdc_station_name": p["station_name"],
            "afdc_city": p["city"],
            "kw_per_plug_status": "ASSUMED 240 kW - not in AFDC data",
            "note": note})
    return sites


def main(seed: int = 42, outdir: str = DEFAULT_OUTDIR) -> None:
    rng = random.Random(seed)
    lib = ProfileLibrary()
    os.makedirs(outdir, exist_ok=True)

    fleet = {"label": "REPRESENTATIVE - not customer data",
             "trucks": [{"id": "T%02d" % (i + 1), "powertrain": "diesel",
                         "battery_kwh": 565.0, "depot": DEPOT}
                        for i in range(20)]}
    legs = build_legs(lib)
    schedule = {"label": "REPRESENTATIVE - not customer data",
                "tasks_by_truck": build_schedule(rng, legs)}
    chargers_depot = {
        "notes": "DEPOT-ONLY scenario (default): chargers only at the fleet "
                 "depot - the realistic drayage status quo. Plug count and "
                 "kW are ASSUMED.",
        "sites": [{"site_id": "DEPOT_CARSON_YARD", "location": DEPOT,
                   "n_plugs": 4, "kw_per_plug": 150.0,
                   "status": "ASSUMED depot buildout"}]}
    chargers_afdc = {
        "notes": "Depot chargers (ASSUMED) plus real public MD/HD-capable "
                 "DCFC stations from AFDC (USDOT/BTS mirror, 2026-07-25); "
                 "see fleetops/data/PROVENANCE.md. kw_per_plug ASSUMED.",
        "sites": chargers_depot["sites"] + afdc_charger_sites()}
    config = {
        "label": "REPRESENTATIVE",
        "seed": seed,
        "season": "summer", "day_type": "weekday",
        "notes": [
            "20 trucks, 3-5 port-to-warehouse round trips/day, windows "
            "within 05:00-19:00, one-way distances 15-45 mi.",
            "I-710 freeway legs (PORT_LB <-> WH_I710_COMMERCE) use travel "
            "time by departure hour from "
            "demos/demo_c_pems/results/corridor_energy.csv (official "
            "Caltrans PeMS D7, June 2-4 2026, averaged per hour and "
            "direction).",
            "Profile mapping: port legs -> drayage_composite, delivery "
            "legs -> baltimore_parcel_delivery, highway legs -> "
            "hhddt_cruise (Demo B normalized real cycles).",
            "Non-freeway leg durations = distance / mean moving speed of "
            "the mapped cycle (computed by make_representative.py).",
            "roadload presets are UNCALIBRATED; energy magnitudes are "
            "typical, not telemetry-backed.",
            "charge_policy default is naive_greedy - the intentionally-"
            "simple baseline an optimizer should beat (charge immediately "
            "when the next leg would land below reserve, no TOU "
            "awareness); smart_baseline is the deterministic rule-based "
            "HEURISTIC bracket (see fleetops/engine.py).",
            "diesel price is NOT assumed here: runs read it from "
            "fleetops/data/diesel_price_ca_eia.json (REAL-EIA, CA "
            "on-highway weekly retail, with as_of week); "
            "diesel_usd_per_gal_fallback below applies only if that "
            "file is absent (old ASSUMED $5.00/gal).",
        ],
        "assumed": {
            "diesel_usd_per_gal_fallback": 5.00,
            "charger_efficiency": 0.90,
            "reserve_soc_frac": 0.15,
            "target_soc_frac": 0.90,
            "battery_kwh": 565.0,
            "pack_charge_limit_kw": 350.0,
            "depot_chargers": "4 x 150 kW",
            "afdc_kw_per_plug": 240.0,
        }}

    def dump(name, obj):
        with open(os.path.join(outdir, name), "w") as fh:
            json.dump(obj, fh, indent=1, sort_keys=True)
            fh.write("\n")

    dump("fleet.json", fleet)
    dump("schedule.json", schedule)
    dump("legs.json", {"legs": legs})
    dump("chargers_depot_only.json", chargers_depot)
    dump("chargers_afdc.json", chargers_afdc)
    dump("config.json", config)
    n_tasks = sum(len(v) for v in schedule["tasks_by_truck"].values())
    print("wrote representative scenario to %s (%d trucks, %d tasks)"
          % (outdir, len(fleet["trucks"]), n_tasks))


if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 42
    outdir = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUTDIR
    main(seed, outdir)
