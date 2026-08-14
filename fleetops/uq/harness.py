"""UQ harness: run the representative fleet day with parameter overrides.

Anchor scenario (task A/B): the representative depot-only ev20
smart_baseline day (all 20 trucks EV, chargers at the depot only). The
diesel-only parameter (bsfc_g_per_kwh) is swept on the diesel day
(depot-only ev00 smart_baseline), where it is the fuel-burn knob.

Overridable parameters and their ASSUMED-RANGE bounds (documented
plausible ranges from the Track-1 spec; they are NOT measured
distributions - calibrate against fleet telemetry before quoting
absolute numbers):

    mass_kg          25000 - 36000   (baseline 32000, CLASS8_EV preset)
    crr              +-20% of 0.0060 -> 0.0048 - 0.0072
    cd               +-15% of 0.60   -> 0.51   - 0.69
    drivetrain_eff   0.85 - 0.95     (baseline 0.90)
    regen_eff        0.30 - 0.75     (baseline 0.60)
    charger_eff      0.85 - 0.95     (baseline 0.90, engine.CHARGER_EFF)
    plug_kw          150 - 350       (baseline 150; PACK_LIMIT_KW=350
                                      caps battery-side power, so the
                                      whole range is usable)
    battery_kwh      400 - 750       (baseline 565)
    bsfc_g_per_kwh   190 - 230       (baseline 210; DIESEL DAY only -
                                      it cannot affect the all-EV day)

Implementation notes (all deterministic, no RNG anywhere):
  * Vehicle-parameter overrides go through a ParamProfileLibrary, a
    ProfileLibrary subclass that runs roadload.simulate with
    dataclasses.replace()d presets instead of the module constants.
  * charger_eff is a module constant in fleetops.engine (CHARGER_EFF);
    the harness sets fleetops.engine.CHARGER_EFF for the duration of
    one run and restores it in a finally block. Runs are sequential.
  * plug_kw / battery_kwh rebuild the ChargerSite / Truck dataclasses.
  * $/day is energy_usd_day + diesel_usd_day. The tariff's monthly
    facilities demand charge is reported separately (demand_usd_month)
    and NOT amortized into $/day; on the shipped SCE TOU-EV-9
    transcription it is $0/month anyway.
"""

from __future__ import annotations

import dataclasses
import os
import sys
from typing import Dict, Optional, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

import fleetops.engine as _engine  # noqa: E402
from fleetops import run_day as _rd  # noqa: E402
from fleetops.profiles import NORMALIZED_CYCLE_DIR, ProfileLibrary  # noqa: E402
from fleetops.schemas import ChargerSite, Truck  # noqa: E402
from roadload import CLASS8_DIESEL, CLASS8_EV, simulate  # noqa: E402

UQ_DIR = _HERE

# (lo, hi, baseline, unit, note) - all ASSUMED-RANGE, see module docstring.
RANGES = {
    "mass_kg":        (25000.0, 36000.0, CLASS8_EV.mass_kg, "kg",
                       "EV gross mass"),
    "crr":            (0.0048, 0.0072, CLASS8_EV.crr, "-",
                       "rolling resistance; +-20% of preset"),
    "cd":             (0.51, 0.69, CLASS8_EV.cd, "-",
                       "aero drag coeff; +-15% of preset"),
    "drivetrain_eff": (0.85, 0.95, CLASS8_EV.drivetrain_eff, "-",
                       "EV battery-to-wheel efficiency"),
    "regen_eff":      (0.30, 0.75, CLASS8_EV.regen_eff, "-",
                       "regen wheel-to-battery efficiency"),
    "charger_eff":    (0.85, 0.95, _engine.CHARGER_EFF, "-",
                       "grid-to-battery charger efficiency"),
    "plug_kw":        (150.0, 350.0, 150.0, "kW",
                       "depot plug power (baseline = scenario value)"),
    "battery_kwh":    (400.0, 750.0, 565.0, "kWh",
                       "EV pack size"),
    "bsfc_g_per_kwh": (190.0, 230.0, CLASS8_DIESEL.bsfc_g_per_kwh,
                       "g/kWh", "diesel BSFC (diesel day ev00 only)"),
}
PARAM_ORDER = list(RANGES)  # fixed order, used by sampling and outputs

# Parameters that change the roadload vehicle presets (per powertrain).
_EV_VEHICLE_KEYS = ("mass_kg", "crr", "cd", "drivetrain_eff", "regen_eff")
_DIESEL_VEHICLE_KEYS = ("bsfc_g_per_kwh",)


class ParamProfileLibrary(ProfileLibrary):
    """ProfileLibrary that uses caller-supplied vehicle presets."""

    def __init__(self, ev_params=CLASS8_EV, diesel_params=CLASS8_DIESEL,
                 cycle_dir: str = NORMALIZED_CYCLE_DIR):
        super().__init__(cycle_dir)
        self._params = {"ev": ev_params, "diesel": diesel_params}

    def leg_energy(self, profile: str, distance_mi: float,
                   powertrain: str) -> Tuple[float, float]:
        key = (profile, int(round(distance_mi * 160.9344)), powertrain)
        if key not in self._energy_cache:
            cyc = self.leg_cycle(profile, distance_mi)
            res = simulate(cyc, self._params[powertrain])
            energy = (res.energy_kwh if powertrain == "ev"
                      else res.fuel_gal)
            self._energy_cache[key] = (energy, res.distance_miles)
        return self._energy_cache[key]


def build_params(overrides: Dict[str, float]):
    """-> (ev_params, diesel_params) with overrides applied."""
    ev_kw = {k: overrides[k] for k in _EV_VEHICLE_KEYS if k in overrides}
    dz_kw = {k: overrides[k] for k in _DIESEL_VEHICLE_KEYS
             if k in overrides}
    ev = dataclasses.replace(CLASS8_EV, **ev_kw) if ev_kw else CLASS8_EV
    dz = (dataclasses.replace(CLASS8_DIESEL, **dz_kw) if dz_kw
          else CLASS8_DIESEL)
    return ev, dz


# Profile libraries are cached per parameter set: two runs that share the
# same vehicle physics (e.g. only charger_eff differs) reuse leg energies.
_LIB_CACHE: Dict[tuple, ParamProfileLibrary] = {}


def _library(ev_params, diesel_params) -> ParamProfileLibrary:
    key = (ev_params, diesel_params)
    if key not in _LIB_CACHE:
        _LIB_CACHE[key] = ParamProfileLibrary(ev_params, diesel_params)
    return _LIB_CACHE[key]


def run_representative_day(overrides: Optional[Dict[str, float]] = None,
                           n_ev: int = 20,
                           policy: str = "smart_baseline",
                           chargers: str = "depot_only") -> Dict:
    """One deterministic fleet-day run; -> metrics dict.

    Metrics:
        completion_pct  100 * completed tasks / scheduled tasks
        cost_usd_day    TOU energy $ + diesel $ for the day (demand
                        charge reported separately, not amortized)
        grid_kwh_day    grid-side energy through the chargers
    plus context fields (n_late, demand_usd_month, statuses).
    """
    overrides = dict(overrides or {})
    unknown = set(overrides) - set(RANGES)
    if unknown:
        raise ValueError("unknown override(s): %s" % sorted(unknown))

    fleet, schedule, legs, sites, tariff = _rd.load_scenario(chargers)
    fleet = _rd.electrify(fleet, n_ev)
    if "battery_kwh" in overrides:
        fleet = [dataclasses.replace(t, battery_kwh=float(
            overrides["battery_kwh"])) for t in fleet]
    if "plug_kw" in overrides:
        sites = [dataclasses.replace(s, kw_per_plug=float(
            overrides["plug_kw"])) for s in sites]

    ev_params, dz_params = build_params(overrides)
    profiles = _library(ev_params, dz_params)
    cfg = _rd.default_sim_config(policy)

    old_eff = _engine.CHARGER_EFF
    try:
        if "charger_eff" in overrides:
            _engine.CHARGER_EFF = float(overrides["charger_eff"])
        sim = _rd.run_day(fleet, schedule, legs, sites, tariff,
                          profiles, cfg)
    finally:
        _engine.CHARGER_EFF = old_eff

    s = sim.summary()
    return {
        "completion_pct": 100.0 * s["completion_rate"],
        "cost_usd_day": s["energy_usd_day"] + s["diesel_usd_day"],
        "grid_kwh_day": s["grid_kwh_day"],
        "energy_usd_day": s["energy_usd_day"],
        "diesel_usd_day": s["diesel_usd_day"],
        "diesel_gal": s["diesel_gal"],
        "demand_usd_month": s["demand_usd_month"],
        "on_peak_kwh": s["kwh_by_period"].get("on_peak", 0.0),
        "n_tasks": s["n_tasks"],
        "n_completed": s["n_completed"],
        "n_late": s["n_late"],
        "battery_kwh_driven": s["battery_kwh_driven"],
        "queue_wait_min_total": s["queue_wait_min_total"],
        "n_stranded": len(s["stranded_trucks"]),
        "n_returned_low_soc": len(s["returned_low_soc_trucks"]),
        "n_horizon_incomplete": len(s["horizon_incomplete_trucks"]),
    }


def used_legs(n_ev: int = 20, policy: str = "smart_baseline",
              chargers: str = "depot_only"):
    """Distinct (profile, distance_mi) legs actually DRIVEN on the day
    (drive / deadhead / detour rows with distance > 0), with counts.
    Deterministic; used by the FASTSim cross-check (task C)."""
    fleet, schedule, legs, sites, tariff = _rd.load_scenario(chargers)
    fleet = _rd.electrify(fleet, n_ev)
    cfg = _rd.default_sim_config(policy)
    sim = _rd.run_day(fleet, schedule, legs, sites, tariff,
                      ProfileLibrary(), cfg)
    used: Dict[Tuple[str, float], int] = {}
    for tid in sorted(sim.trucks):
        for row in sim.trucks[tid].rows:
            if row["distance_mi"] > 0 and row["profile"]:
                key = (row["profile"], row["distance_mi"])
                used[key] = used.get(key, 0) + 1
    return sorted(used.items())
