"""Road-load drive-cycle energy model for heavy trucks and passenger cars.

This module is the standalone reference implementation that will later be
ported into the LPSim CUDA kernel, replacing calculateGasConsumption at
src/simulator/cuda_traffic_sim.cu:1531, which receives per-second v and dv_dt.

Physics (SI units internally; v in m/s, a in m/s^2, forces in N, power in kW):

Grade g is a ratio (rise/run); theta = atan(g).

Wheel force components for vehicle parameters p:

    F_roll    = p.crr * p.mass_kg * GRAVITY * cos(theta)
                (applied only when v > 1e-3 m/s; no rolling drag at standstill)
    F_aero    = 0.5 * AIR_DENSITY * p.cd * p.frontal_area_m2 * v * v
    F_grade   = p.mass_kg * GRAVITY * sin(theta)
    F_inertia = p.mass_kg * (1 + p.rotating_mass_factor) * a

    P_wheel_kw = (F_roll + F_aero + F_grade + F_inertia) * v / 1000

EV battery power (kW, positive = discharge):

    if P_wheel_kw >= 0:
        prop = P_wheel_kw / p.drivetrain_eff
    else:
        prop = max(P_wheel_kw * p.regen_eff, -p.regen_power_limit_kw)
        # friction brakes absorb the remainder
    P_batt_kw = prop + p.aux_kw

Diesel fuel rate (g/s):

    P_eng_kw = max(P_wheel_kw, 0) / p.drivetrain_eff + p.aux_kw
    fuel_gps = max(p.idle_fuel_g_per_s, p.bsfc_g_per_kwh * P_eng_kw / 3600)
    # the max() means fuel never drops below idle; no fuel recovery when braking

Discretization (known, documented bias)
---------------------------------------
The per-step power is evaluated at the END-of-step speed v[i] with
a[i] = (v[i] - v[i-1]) / dt (backward difference), and distance is the
right-endpoint rectangle sum(v[i] * dt).  This deliberately matches the
per-second (v, dv_dt) endpoint interface of the LPSim CUDA kernel this
model will replace.  Consequences:

* A braking step that ends at v = 0 recovers zero regen for that step, so
  regen on full stops is systematically undercounted (and acceleration
  cost overcounted) by O(a*dt/v) per step.  The bias is strictly
  dissipative: it never creates energy.
* Integrals are only accurate for smooth traces at small dt.  Use
  dt <= 1 s; large dt with big speed jumps makes distance and energy
  diverge from the trapezoid-consistent values without bound.

Speeds must be non-negative (Cycle enforces this); the force expressions
above assume forward motion and are not sign-correct for reverse driving.

Numeric parameters used with this model are typical magnitude; calibrate
against fleet telemetry before quoting absolute numbers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, List, Optional

from .params import VehicleParams

if TYPE_CHECKING:
    from .cycles import Cycle

# Physical constants (SI).
GRAVITY = 9.81  # m/s^2, standard gravitational acceleration
AIR_DENSITY = 1.225  # kg/m^3, sea-level standard air density

# Unit-conversion constants for callers converting at I/O boundaries
# (e.g. 60 mph = 60 / MPH_PER_MPS m/s; see examples/demo_energy.py).
# All internal math is SI.
MPH_PER_MPS = 2.2369362920544  # miles-per-hour per meter-per-second
MILES_PER_METER = 1.0 / 1609.344  # statute miles per meter


def wheel_power_kw(v_mps: float, a_mps2: float, grade: float, p: VehicleParams) -> float:
    """Tractive power demand at the wheels in kW.

    Arguments:
        v_mps: vehicle speed in m/s; must be >= 0 (the force expressions
            are not sign-correct for reverse motion).
        a_mps2: longitudinal acceleration in m/s^2.
        grade: road grade as a ratio (rise/run); theta = atan(grade).
        p: vehicle parameters.

    Implements exactly:
        F_roll    = p.crr * p.mass_kg * GRAVITY * cos(theta)   (only when v > 1e-3)
        F_aero    = 0.5 * AIR_DENSITY * p.cd * p.frontal_area_m2 * v*v
        F_grade   = p.mass_kg * GRAVITY * sin(theta)
        F_inertia = p.mass_kg * (1 + p.rotating_mass_factor) * a
        P_wheel_kw = (F_roll + F_aero + F_grade + F_inertia) * v / 1000
    """
    theta = math.atan(grade)
    f_roll = 0.0
    if v_mps > 1e-3:  # no rolling drag at standstill
        f_roll = p.crr * p.mass_kg * GRAVITY * math.cos(theta)
    f_aero = 0.5 * AIR_DENSITY * p.cd * p.frontal_area_m2 * v_mps * v_mps
    f_grade = p.mass_kg * GRAVITY * math.sin(theta)
    f_inertia = p.mass_kg * (1.0 + p.rotating_mass_factor) * a_mps2
    return (f_roll + f_aero + f_grade + f_inertia) * v_mps / 1000.0


def ev_battery_power_kw(p_wheel_kw: float, p: VehicleParams) -> "tuple[float, float]":
    """Battery power for an EV powertrain in kW (positive = discharge).

    Returns (P_batt_kw, prop_kw) where prop_kw is the propulsion/regen term
    before auxiliary load:
        if P_wheel_kw >= 0: prop = P_wheel_kw / p.drivetrain_eff
        else:               prop = max(P_wheel_kw * p.regen_eff,
                                       -p.regen_power_limit_kw)
        P_batt_kw = prop + p.aux_kw
    Friction brakes absorb whatever negative wheel power regen does not.
    """
    if p_wheel_kw >= 0.0:
        prop = p_wheel_kw / p.drivetrain_eff
    else:
        prop = max(p_wheel_kw * p.regen_eff, -p.regen_power_limit_kw)
    return prop + p.aux_kw, prop


def diesel_engine_power_kw(p_wheel_kw: float, p: VehicleParams) -> float:
    """Diesel engine shaft power in kW:
    P_eng_kw = max(P_wheel_kw, 0) / p.drivetrain_eff + p.aux_kw
    """
    return max(p_wheel_kw, 0.0) / p.drivetrain_eff + p.aux_kw


def diesel_fuel_rate_gps(p_eng_kw: float, p: VehicleParams) -> float:
    """Diesel fuel mass flow in g/s:
    fuel_gps = max(p.idle_fuel_g_per_s, p.bsfc_g_per_kwh * P_eng_kw / 3600)
    The max() means fuel never drops below idle; there is no fuel recovery
    when braking.
    """
    return max(p.idle_fuel_g_per_s, p.bsfc_g_per_kwh * p_eng_kw / 3600.0)


@dataclass
class CycleResult:
    """Aggregate results of simulating one drive cycle.

    Fields:
        duration_s: cycle duration in seconds.
        distance_m: distance traveled in meters (right-endpoint sum of
            v*dt; see the module docstring for the discretization bias).
        distance_miles: distance in statute miles.
        energy_kwh: net battery energy drawn in kWh (EV; 0.0 for ICE).
        regen_kwh: energy recovered into the battery in kWh (EV; 0.0 for ICE).
        fuel_g: fuel burned in grams (0.0 for EV).
        fuel_gal: fuel burned in US gallons (0.0 for EV), using
            params.fuel_g_per_gal for the fuel's density.
        kwh_per_mile: net battery energy per mile (None for ICE).
        mpg: miles per US gallon of fuel (None for EV).
        min_soc: minimum battery state of charge over the cycle, as a
            fraction (None when battery_kwh == 0). soc is NOT clamped in
            either direction: it may exceed soc_start — and even pass 1.0
            — on long descents, because regen is never curtailed by pack
            state (a real pack would divert to friction brakes when full).
        end_soc: state of charge at the end of the cycle (None when
            battery_kwh == 0); also not clamped.
        traces: when requested, dict of per-step lists: "v" (m/s),
            "a" (m/s^2), "wheel_kw" (wheel power, kW), "source_kw"
            (battery power for EV, engine power for diesel, kW).
    """

    duration_s: float
    distance_m: float
    distance_miles: float
    energy_kwh: float
    regen_kwh: float
    fuel_g: float
    fuel_gal: float
    kwh_per_mile: Optional[float]
    mpg: Optional[float]
    min_soc: Optional[float]
    end_soc: Optional[float]
    traces: Optional[Dict[str, List[float]]] = None


def simulate(
    cycle: "Cycle",
    params: VehicleParams,
    soc_start: float = 0.9,
    keep_traces: bool = False,
) -> CycleResult:
    """Simulate a drive cycle for one vehicle and return aggregate energy use.

    Acceleration is computed by backward difference on the speed trace:
        a[i] = (v[i] - v[i-1]) / dt   for i >= 1
        a[0] = 0
    This matches the per-second (v, dv_dt) interface of the LPSim CUDA
    kernel this model will replace.

    Per-step integration (dt in seconds):
        EV:     energy_kwh += P_batt_kw * dt / 3600
                regen_kwh  += (-prop) * dt / 3600   whenever prop < 0
        Diesel: fuel_g     += fuel_gps * dt

    State of charge (EV with battery_kwh > 0):
        soc = soc_start - cumulative_energy_kwh / battery_kwh
    soc is not clamped in either direction: it may exceed soc_start (and
    1.0) on long descents where regeneration exceeds consumption, because
    regen is never curtailed by pack state.  min_soc/end_soc are None
    when params.battery_kwh == 0.

    Known discretization bias: power uses the end-of-step speed, so a
    step that brakes to v = 0 recovers zero regen for that step (regen on
    full stops is undercounted).  See the module docstring; keep dt <= 1 s.
    """
    dt = cycle.dt
    speeds = cycle.speeds
    grades = cycle.grades
    is_ev = params.powertrain == "ev"
    has_battery = is_ev and params.battery_kwh > 0.0

    energy_kwh = 0.0
    regen_kwh = 0.0
    fuel_g = 0.0
    min_soc: Optional[float] = soc_start if has_battery else None

    trace_v: List[float] = []
    trace_a: List[float] = []
    trace_wheel: List[float] = []
    trace_source: List[float] = []

    v_prev = speeds[0] if speeds else 0.0
    for i, v in enumerate(speeds):
        a = 0.0 if i == 0 else (v - v_prev) / dt
        v_prev = v
        p_wheel = wheel_power_kw(v, a, grades[i], params)

        if is_ev:
            p_batt, prop = ev_battery_power_kw(p_wheel, params)
            energy_kwh += p_batt * dt / 3600.0
            if prop < 0.0:
                regen_kwh += (-prop) * dt / 3600.0
            source_kw = p_batt
            if has_battery:
                soc = soc_start - energy_kwh / params.battery_kwh
                if soc < min_soc:  # type: ignore[operator]
                    min_soc = soc
        else:
            p_eng = diesel_engine_power_kw(p_wheel, params)
            fuel_g += diesel_fuel_rate_gps(p_eng, params) * dt
            source_kw = p_eng

        if keep_traces:
            trace_v.append(v)
            trace_a.append(a)
            trace_wheel.append(p_wheel)
            trace_source.append(source_kw)

    distance_m = cycle.distance_m
    distance_miles = cycle.distance_miles
    fuel_gal = fuel_g / params.fuel_g_per_gal

    kwh_per_mile: Optional[float] = None
    mpg: Optional[float] = None
    if is_ev:
        if distance_miles > 0.0:
            kwh_per_mile = energy_kwh / distance_miles
    else:
        if fuel_gal > 0.0:
            mpg = distance_miles / fuel_gal

    end_soc: Optional[float] = None
    if has_battery:
        end_soc = soc_start - energy_kwh / params.battery_kwh

    traces: Optional[Dict[str, List[float]]] = None
    if keep_traces:
        traces = {
            "v": trace_v,
            "a": trace_a,
            "wheel_kw": trace_wheel,
            "source_kw": trace_source,
        }

    return CycleResult(
        duration_s=cycle.duration_s,
        distance_m=distance_m,
        distance_miles=distance_miles,
        energy_kwh=energy_kwh,
        regen_kwh=regen_kwh,
        fuel_g=fuel_g,
        fuel_gal=fuel_gal,
        kwh_per_mile=kwh_per_mile,
        mpg=mpg,
        min_soc=min_soc,
        end_soc=end_soc,
        traces=traces,
    )
