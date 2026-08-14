"""Vehicle parameter definitions and presets for the road-load model.

All quantities are SI unless the field name says otherwise. All preset
values are typical magnitude; calibrate against fleet telemetry before
quoting absolute numbers.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VehicleParams:
    """Immutable vehicle description for the road-load model.

    Fields:
        name: human-readable label.
        powertrain: "ev" or "diesel".
        mass_kg: gross vehicle mass in kg.
        cd: aerodynamic drag coefficient (dimensionless).
        frontal_area_m2: frontal area in m^2.
        crr: rolling-resistance coefficient (dimensionless).
        rotating_mass_factor: fraction of mass added to represent rotating
            inertia (dimensionless; default 0.06).
        drivetrain_eff: battery-to-wheel (EV) or engine-to-wheel (diesel)
            efficiency, 0..1.
        aux_kw: constant auxiliary/hotel load in kW (HVAC, electronics).
        regen_eff: wheel-to-battery efficiency during regenerative braking,
            0..1 (EV only; 0.0 disables regen).
        regen_power_limit_kw: maximum battery charging power from regen in
            kW (EV only; the friction brakes absorb the remainder).
        battery_kwh: usable battery capacity in kWh (0.0 means no battery
            state-of-charge tracking).
        bsfc_g_per_kwh: brake-specific fuel consumption in g/kWh (ICE).
        idle_fuel_g_per_s: idle fuel mass flow in g/s (ICE floor).
        fuel_g_per_gal: fuel mass per US gallon in g/gal.  Depends on the
            fuel: diesel 0.84 kg/L x 3.785 L/gal ~= 3179 g/gal (default);
            gasoline 0.745 kg/L x 3.785 L/gal ~= 2820 g/gal.  Presets must
            override this to match their fuel.
    """

    name: str
    powertrain: str  # "ev" or "diesel"
    mass_kg: float
    cd: float
    frontal_area_m2: float
    crr: float
    drivetrain_eff: float
    aux_kw: float
    rotating_mass_factor: float = 0.06
    regen_eff: float = 0.0
    regen_power_limit_kw: float = 0.0
    battery_kwh: float = 0.0
    bsfc_g_per_kwh: float = 210.0
    idle_fuel_g_per_s: float = 0.88
    fuel_g_per_gal: float = 3179.0  # diesel by default; override per fuel


# Preset parameter sets. Values are typical magnitude; calibrate against
# fleet telemetry before quoting absolute numbers.

CLASS8_DIESEL = VehicleParams(
    name="Class 8 diesel tractor-trailer",
    powertrain="diesel",
    mass_kg=30000.0,
    cd=0.62,
    frontal_area_m2=10.0,
    crr=0.0065,
    drivetrain_eff=0.85,
    aux_kw=6.0,
    bsfc_g_per_kwh=210.0,
    idle_fuel_g_per_s=0.88,
)

CLASS8_EV = VehicleParams(
    name="Class 8 battery-electric tractor-trailer",
    powertrain="ev",
    mass_kg=32000.0,
    cd=0.60,
    frontal_area_m2=10.0,
    crr=0.0060,
    drivetrain_eff=0.90,
    aux_kw=5.0,
    regen_eff=0.60,
    regen_power_limit_kw=300.0,
    battery_kwh=565.0,
)

PASSENGER_CAR_ICE = VehicleParams(
    name="Passenger car, gasoline",
    powertrain="diesel",  # same engine model; bsfc/idle set for gasoline
    mass_kg=1600.0,
    cd=0.30,
    frontal_area_m2=2.3,
    crr=0.009,
    drivetrain_eff=0.85,
    aux_kw=1.5,
    bsfc_g_per_kwh=250.0,
    idle_fuel_g_per_s=0.20,
    fuel_g_per_gal=2820.0,  # gasoline 0.745 kg/L, not the diesel default
)

PASSENGER_CAR_EV = VehicleParams(
    name="Passenger car, battery-electric",
    powertrain="ev",
    mass_kg=1900.0,
    cd=0.28,
    frontal_area_m2=2.3,
    crr=0.008,
    drivetrain_eff=0.90,
    aux_kw=1.0,
    regen_eff=0.60,
    regen_power_limit_kw=100.0,
    battery_kwh=75.0,
)
