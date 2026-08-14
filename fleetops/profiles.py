"""Speed-profile library: Demo B normalized cycles -> per-leg energy.

Profile mapping convention (documented, used by the representative
scenario): port/drayage arterial legs -> "drayage_composite"; delivery
legs -> "baltimore_parcel_delivery"; highway legs -> "hhddt_cruise".
Any normalized cycle name in demos/demo_b_fleetdna/data/normalized/ is
accepted as a profile ref.

Leg-energy method (documented): the 1 Hz cycle speed trace is tiled
(repeated end-to-end) until cumulative distance reaches the leg's
distance_mi, then truncated at the first second where the target is
reached. The truncated trace is fed to roadload.simulate with the
CLASS8_EV or CLASS8_DIESEL preset. Distance error is at most one
second of travel (< ~30 m); a truncation may cut mid-motion, dropping
one final deceleration (conservative for EVs because the lost regen is
not credited).

HEAD-OF-CYCLE COMPOSITION BIAS (measured, not negligible): a leg
shorter than the cycle's native distance uses only the HEAD of the
cycle, whose speed/accel composition differs from the whole. Measured
with this class (CLASS8_EV preset): drayage_composite has native
distance 35.21 mi at 2.627 kWh/mi over the full cycle, but truncating
to 8 mi yields 3.249 kWh/mi (+23.7%) and to 16 mi yields 3.164 kWh/mi
(+20.5%). The shipped scenario's 8-mi DEPOT<->PORT legs sit exactly in
this regime, so their kWh/mi is systematically higher than the
full-cycle average — a documented modeling choice (the head of the
drayage cycle is queue/creep-heavy), not a bug; it disappears when a
leg-specific measured trace replaces the tiled cycle.

The leg's *timeline* duration
comes from legs.json (Demo C measured times for I-710 legs), which may
differ from the tiled-cycle duration; energy is computed from the cycle
because roadload needs a second-by-second speed trace, while the
timeline honors the measured travel time. Results are cached per
(profile, distance rounded to 10 m, powertrain).
"""

from __future__ import annotations

import csv
import os
from typing import Dict, List, Tuple

from roadload import CLASS8_DIESEL, CLASS8_EV, Cycle, simulate

METERS_PER_MILE = 1609.344

_PACKAGED_CYCLE_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data", "cycles")
_REPO_CYCLE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "demos", "demo_b_fleetdna", "data", "normalized")
# Packaged copy first (works for pip installs); repo demos tree as fallback.
NORMALIZED_CYCLE_DIR = (
    _PACKAGED_CYCLE_DIR if os.path.isdir(_PACKAGED_CYCLE_DIR) else _REPO_CYCLE_DIR
)


class ProfileLibrary:
    def __init__(self, cycle_dir: str = NORMALIZED_CYCLE_DIR):
        self.cycle_dir = cycle_dir
        self._speeds: Dict[str, List[float]] = {}
        self._energy_cache: Dict[Tuple[str, int, str], Tuple[float, float]] = {}

    def speeds(self, profile: str) -> List[float]:
        if profile not in self._speeds:
            path = os.path.join(self.cycle_dir, profile + ".csv")
            with open(path) as fh:
                rows = list(csv.DictReader(fh))
            sp = [float(r["speed_mps"]) for r in rows]
            if not sp:
                raise ValueError("empty profile %s" % profile)
            if sum(sp) <= 0.0:
                raise ValueError("profile %s has zero distance" % profile)
            self._speeds[profile] = sp
        return self._speeds[profile]

    def leg_cycle(self, profile: str, distance_mi: float) -> Cycle:
        """Tile the profile to the leg distance (see module docstring)."""
        if distance_mi <= 0.0:
            raise ValueError("distance_mi must be > 0")
        sp = self.speeds(profile)
        target_m = distance_mi * METERS_PER_MILE
        out: List[float] = []
        cum = 0.0
        i = 0
        n = len(sp)
        # hard cap prevents an infinite loop on a pathological profile
        max_steps = int(target_m) * 4 + 10 * n
        while cum < target_m and len(out) < max_steps:
            v = sp[i % n]
            out.append(v)
            cum += v  # dt = 1 s
            i += 1
        return Cycle(dt=1.0, speeds=out)

    def leg_energy(self, profile: str, distance_mi: float,
                   powertrain: str) -> Tuple[float, float]:
        """-> (energy, actual_distance_mi).

        energy is kWh at the battery for "ev", gallons for "diesel".
        """
        key = (profile, int(round(distance_mi * 160.9344)), powertrain)
        if key not in self._energy_cache:
            cyc = self.leg_cycle(profile, distance_mi)
            params = CLASS8_EV if powertrain == "ev" else CLASS8_DIESEL
            res = simulate(cyc, params)
            energy = res.energy_kwh if powertrain == "ev" else res.fuel_gal
            self._energy_cache[key] = (energy, res.distance_miles)
        return self._energy_cache[key]
