# Demo A environment: NREL FASTSim

Created 2026-07-25. All API notes below were verified by actually running code in this
environment (not from memory); the verification outputs are quoted where relevant.

## Environment

- Python: `/usr/bin/python3` (system Python 3.9.6, arm64). No Homebrew/pyenv/conda
  pythons exist on this machine, so 3.9 was the only option.
- venv: `demos/.venv`
- Install command that worked (binary wheels only, no source build needed):

  ```sh
  PIP_ONLY_BINARY=:all: demos/.venv/bin/pip install fastsim pandas matplotlib
  ```

- Installed: **fastsim 2.1.5** (cp39 macosx arm64 wheel), pandas 2.3.3, matplotlib 3.9.4,
  numpy 2.0.2.
- Harmless warning on every import: `No module named 'pymoo'` — only affects
  `fastsim.calibration`, which we do not use.

## Smoke test (actual output)

```
fastsim version: 2.1.5
cycle name: udds | n steps: 1370 | duration s: 1369.0
vehicle: 2016 TOYOTA Corolla 4cyl 2WD | veh_pt_type: Conv
mpgge: 37.03717676367573
fuel kWh (fs_kwh_out_ach total): 6.78064263451908
dist miles: 7.452102665459913
```

## Verified API notes (fastsim 2.1.5)

### (a) Custom vehicle

`fastsim.vehicle.Vehicle` is a Python dataclass with 110 fields. The practical route is
to `copy.deepcopy()` a preset, override fields, then call `veh.set_derived()` (required —
it recomputes `veh_kg`, efficiency arrays, etc.). Verified working:

```python
import copy
from fastsim import vehicle
veh = copy.deepcopy(vehicle.Vehicle.from_vehdb(25))
veh.veh_override_kg = 30000.0   # total mass override, kg (sets veh_kg directly)
veh.drag_coef = 0.62
veh.frontal_area_m2 = 10.0
veh.wheel_rr_coef = 0.0065
veh.aux_kw = 6.0
veh.set_derived()               # veh.veh_kg == 30000.0 afterwards (verified)
```

Field names (verified by dataclass introspection and by running modified vehicles):

- Mass: `veh_override_kg` (total-mass override; else mass is derived from `glider_kg`,
  `cargo_kg`, and component masses). Read back via `veh_kg`.
- Aero/rolling: `drag_coef`, `frontal_area_m2`, `wheel_rr_coef`.
- Aux load: `aux_kw` (kW).
- Powertrain type: `veh_pt_type` in {"Conv", "HEV", "PHEV", "BEV"}.
- Conventional diesel: `fc_max_kw` (engine kW), `fc_eff_type` — valid values are
  `FC_EFF_TYPES = ("SI", "Atkinson", "Diesel", "H2FC", "HD_Diesel")` (vehicle.py line 96);
  "Diesel" gives a peak `fc_eff_array` of 0.42 (verified on preset 25). `fs_kwh` fuel
  store size, `idle_fc_kw` idle power, `trans_eff`, `alt_eff`, `fc_peak_eff_override`.
- BEV: `ess_max_kwh` (battery kWh), `ess_max_kw` (battery power), `mc_max_kw` (motor kW),
  `mc_eff_map` / `mc_peak_eff_override` (F-150 Lightning peak mc_eff 0.95),
  `ess_round_trip_eff` (0.97 on preset 52), `max_regen` (fraction, 0.98 on preset 52),
  `regen_a`/`regen_b` (speed-dependent regen availability curve), `chg_eff`, `trans_eff`.
- Constructors: `Vehicle.from_vehdb(n)`, `Vehicle.from_file(filename, vnum=None)`,
  `Vehicle.from_dict(veh_dict)`, `Vehicle.from_df(...)`.

Note vs our roadload model: FASTSim uses a constant `trans_eff` plus load-dependent
motor/engine efficiency maps, whereas roadload uses one constant battery-to-wheel
`drivetrain_eff`. FASTSim air density is **1.2 kg/m3** (`params.PhysicalProperties()
.air_density_kg_per_m3`, verified) vs our 1.225 — a ~2% aero difference to account for
in comparisons.

### (b) Heavy-duty presets: YES (diesel only)

The bundled vehdb (`fastsim/resources/FASTSim_py_veh_db.csv`, 70 vehicles) includes,
with parameters read back from the loaded objects:

- **#25 "Regional Delivery Class 8 Truck"** (Conv/Diesel): veh_kg 15076, drag_coef 0.8,
  frontal_area_m2 10.0, wheel_rr_coef 0.0092, fc_max_kw 212, aux_kw 10, trans_eff 0.85.
- **#26 "Line Haul Conv"** (Conv/Diesel): veh_kg 21000, drag_coef 0.6,
  frontal_area_m2 8.5, wheel_rr_coef 0.006, fc_max_kw 321, aux_kw 10, trans_eff 0.8.
- **#31 "Class 4 Truck (Isuzu NPR HD)"** (Conv).

There is **no Class-8 BEV preset**; the largest BEVs are pickups (#52 F-150 Lightning,
#70 Silverado EV). A Class-8 BEV must be built by modifying a BEV preset as in (a).

Caveat observed: preset 25 cannot follow UDDS accelerations — FASTSim logs
`trace miss speed 3.07 m/s exceeds tolerance` and the achieved distance is 7.397 mi vs
7.452 requested. Duty cycles for trucks should have truck-feasible accelerations, and
comparisons must use *achieved* speed (see (d)).

### (c) Custom Cycle from arrays

Both of these work (verified):

```python
import numpy as np
from fastsim import cycle
cyc = cycle.Cycle.from_dict({"time_s": t, "mps": v, "grade": g})   # grade optional
# legacy key names cycSecs / cycMps / cycGrade / cycRoadType also accepted
cyc = cycle.Cycle(time_s=t, mps=v, grade=g, road_type=np.zeros_like(t), name="custom")
```

Dataclass fields: `time_s`, `mps`, `grade` (ratio, e.g. 0.02), `road_type`, `name`.
Also `Cycle.from_file("udds")` for built-ins, and `cyc.to_dict()`.

### (d) Per-step outputs for wheel-energy comparison

After `sd = fastsim.simdrive.SimDrive(cyc, veh); sd.sim_drive()`, these are numpy arrays
of length == n cycle steps (all names verified on a finished SimDrive):

- `sd.drag_kw` — aero power. Verified formula:
  `0.5 * 1.2 * drag_coef * frontal_area_m2 * ((v_ach[i-1]+v_ach[i])/2)**3 / 1000`,
  computed from **achieved** speed (checked on a trace-missing cycle: predicted-from-
  achieved matched to all printed digits, predicted-from-requested did not).
- `sd.rr_kw` — rolling power. Verified: `wheel_rr_coef * veh_kg * 9.81 * v_avg_ach / 1000`.
- `sd.ascent_kw` — grade power; `sd.accel_kw` — inertia power; `sd.cyc_tire_inertia_kw`.
- `sd.cyc_whl_kw_req` — total wheel power request. Verified identity on UDDS/preset 25:
  sum(drag+rr+accel+ascent) = 7.9236 kWh == sum(cyc_whl_kw_req) = 7.9236 kWh.
  Note: includes negative (braking) steps; for positive wheel energy take
  `np.clip(arr, 0, None)` before integrating.
- `sd.trans_kw_out_ach` / `sd.trans_kw_in_ach` — transmission output/input (achieved,
  positive-only traction side; 14.17 / 16.67 kWh on that run).
- `sd.cyc_fric_brake_kw`, `sd.cyc_regen_brake_kw` — braking split.
- `sd.aux_in_kw`, `sd.fc_kw_out_ach`, `sd.fs_kw_out_ach`, `sd.fs_kwh_out_ach` (per-step
  fuel kWh; `.sum()` = total fuel), `sd.ess_kw_out_ach`, `sd.mc_mech_kw_out_ach`.
- `sd.mps_ach`, `sd.dist_mi` (per-step miles; `.sum()` = total distance).
- Scalars after `sim_drive()`: `sd.mpgge`, `sd.battery_kwh_per_mi`,
  `sd.electric_kwh_per_mi`.

Physical constants: `fastsim.params.PhysicalProperties()` gives
`air_density_kg_per_m3 = 1.2`, `a_grav_mps2 = 9.81` (verified).

### Custom-vehicle sanity runs (actual outputs, this session)

- Conv preset 25 modified to 30000 kg / cd 0.62 / A 10 / crr 0.0065 / aux 6 kW on UDDS:
  mpgge = 2.9859 (UDDS is not a truck cycle; large trace miss, illustrative only).
- BEV preset 52 modified to 32000 kg / cd 0.60 / A 10 / crr 0.0060 / aux 5 kW /
  565 kWh / 600 kW ESS / 400 kW motor on UDDS: battery_kwh_per_mi = 2.1064
  (same trace-miss caveat).
