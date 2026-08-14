"""Task C: FASTSim-in-the-loop cross-check of the exact product legs.

Run with the Demo A venv python (fastsim 2.1.5 + numpy live there):

    demos/.venv/bin/python \
        -m fleetops.uq.crosscheck_fastsim

For every distinct (profile, distance) leg actually DRIVEN on the
representative depot-only ev20 smart_baseline day (harness.used_legs),
this computes EV leg energy in BOTH models and writes
fleetops/uq/leg_crosscheck.csv:

  * roadload_kwh: EXACTLY what the product uses -
    ProfileLibrary.leg_energy (tiled 1 Hz cycle, CLASS8_EV preset,
    requested speed trace).
  * fastsim_kwh: FASTSim 2.1.5 on the SAME tiled requested cycle, with
    the Demo A EV mirror vehicle (vehdb #52 F-150 Lightning base,
    overridden to CLASS8_EV's mass/cd/A/crr/aux + 565 kWh pack;
    ess_max_kw=600 and mc_max_kw=400 are ASSUMED sizing, as in Demo A).
    Net battery energy = sum(ess_kw_out_ach)/3600, init_soc=0.9.
  * delta_pct = (roadload - fastsim)/fastsim * 100 on the product
    number - the headline column.
  * A finite-power FASTSim truck may not follow the requested trace
    (trace miss). For an apples-to-apples physics check the CSV also
    carries roadload_kwh_achieved (roadload re-run on FASTSim's
    ACHIEVED mps, Demo A's method) and delta_pct_achieved, plus
    max_trace_miss_mps and achieved distance.

Known systematic differences (documented in Demo A RESULTS.md, not
tuned away here): air density 1.225 vs 1.2 kg/m^3, rotating-mass
factor 1.06 vs none, endpoint vs midpoint integration, constant 0.90
drivetrain efficiency vs mapped motor+trans, regen 0.60/300 kW vs
FASTSim's speed-dependent availability curve.
"""

from __future__ import annotations

import copy
import csv
import logging
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

import numpy as np  # noqa: E402  (venv dependency)

from fleetops.profiles import ProfileLibrary  # noqa: E402
from fleetops.uq import harness  # noqa: E402
from roadload import CLASS8_EV, simulate  # noqa: E402
from roadload.cycles import Cycle as RLCycle  # noqa: E402

logging.getLogger("fastsim").setLevel(logging.ERROR)
from fastsim import cycle as fscycle  # noqa: E402
from fastsim import simdrive, vehicle  # noqa: E402

# Demo A EV mirror recipe (demos/demo_a_fastsim/run_benchmark.py):
EV_BASE_VNUM = 52
EV_OVERRIDES = {
    "veh_override_kg": CLASS8_EV.mass_kg,
    "drag_coef": CLASS8_EV.cd,
    "frontal_area_m2": CLASS8_EV.frontal_area_m2,
    "wheel_rr_coef": CLASS8_EV.crr,
    "aux_kw": CLASS8_EV.aux_kw,
    "ess_max_kwh": CLASS8_EV.battery_kwh,
    "ess_max_kw": 600.0,   # ASSUMED sizing (roadload has no limit)
    "mc_max_kw": 400.0,    # ASSUMED sizing (roadload has no limit)
}

OUT_CSV = os.path.join(_HERE, "leg_crosscheck.csv")


def build_ev_mirror():
    ev = copy.deepcopy(vehicle.Vehicle.from_vehdb(EV_BASE_VNUM))
    for k, v in EV_OVERRIDES.items():
        setattr(ev, k, v)
    ev.set_derived()
    assert abs(ev.veh_kg - CLASS8_EV.mass_kg) < 1e-6, ev.veh_kg
    return ev


def main():
    lib = ProfileLibrary()
    ev = build_ev_mirror()
    legs = harness.used_legs()  # deterministic, sorted
    rows = []
    for (profile, dist_mi), n_times in legs:
        rl_kwh, rl_dist = lib.leg_energy(profile, dist_mi, "ev")
        cyc = lib.leg_cycle(profile, dist_mi)
        n = len(cyc.speeds)
        t = np.arange(n, dtype=float)
        fs_cyc = fscycle.Cycle.from_dict({
            "time_s": t, "mps": np.asarray(cyc.speeds, dtype=float),
            "grade": np.zeros(n), "name": "%s_%gmi" % (profile, dist_mi)})
        sd = simdrive.SimDrive(fs_cyc, copy.deepcopy(ev))
        sd.sim_drive(init_soc=0.9)
        fs_kwh = float(np.asarray(sd.ess_kw_out_ach).sum()) / 3600.0
        v_req = np.asarray(fs_cyc.mps, dtype=float)
        v_ach = np.clip(np.asarray(sd.mps_ach, dtype=float), 0.0, None)
        miss = float(np.max(np.abs(v_ach - v_req)))
        dist_ach = float(np.asarray(sd.dist_mi).sum())
        res_ach = simulate(RLCycle(dt=1.0, speeds=list(v_ach)), CLASS8_EV)
        rows.append({
            "profile": profile,
            "distance_mi": dist_mi,
            "times_driven": n_times,
            "roadload_kwh": rl_kwh,
            "fastsim_kwh": fs_kwh,
            "delta_pct": 100.0 * (rl_kwh - fs_kwh) / fs_kwh,
            "roadload_kwh_achieved": res_ach.energy_kwh,
            "delta_pct_achieved":
                100.0 * (res_ach.energy_kwh - fs_kwh) / fs_kwh,
            "roadload_dist_mi": rl_dist,
            "fastsim_dist_ach_mi": dist_ach,
            "max_trace_miss_mps": miss,
            "cycle_steps_s": n,
        })
        print("%-28s %6.2f mi  RL %8.3f  FS %8.3f  d %+6.2f%%  "
              "(achieved d %+6.2f%%, miss %.2f m/s)"
              % (profile, dist_mi, rl_kwh, fs_kwh, rows[-1]["delta_pct"],
                 rows[-1]["delta_pct_achieved"], miss))

    deltas = sorted(abs(r["delta_pct"]) for r in rows)
    med = (deltas[len(deltas) // 2] if len(deltas) % 2
           else 0.5 * (deltas[len(deltas) // 2 - 1]
                       + deltas[len(deltas) // 2]))
    mx = max(deltas)
    cols = list(rows[0])
    with open(OUT_CSV, "w", newline="") as fh:
        fh.write("# leg_crosscheck.csv - EV leg energy, roadload (product"
                 " path: ProfileLibrary.leg_energy, tiled requested trace,"
                 " CLASS8_EV UNCALIBRATED preset) vs FASTSim 2.1.5 (Demo A"
                 " EV mirror, same tiled cycle; net battery kWh,"
                 " init_soc=0.9)\n")
        fh.write("# legs: every distinct (profile, distance) actually"
                 " driven on the representative depot-only ev20"
                 " smart_baseline day\n")
        fh.write("# delta_pct = (roadload - fastsim)/fastsim*100 on the"
                 " requested trace; *_achieved columns re-run roadload on"
                 " FASTSim's achieved mps (Demo A method)\n")
        fh.write("# max |delta_pct| = %.6g, median |delta_pct| = %.6g"
                 " (over %d legs)\n" % (mx, med, len(rows)))
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: (("%.10g" % v) if isinstance(v, float) else v)
                        for k, v in r.items()})
    print("max |delta| %.2f%%  median |delta| %.2f%%  -> %s"
          % (mx, med, OUT_CSV))


if __name__ == "__main__":
    main()
