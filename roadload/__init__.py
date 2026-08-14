"""Road-load drive-cycle energy model.

Reference implementation (pure Python, standard library only) of a Class 8
diesel and battery-electric road-load model with regenerative braking.
Parameters are typical magnitude; calibrate against fleet telemetry before
quoting absolute numbers.
"""

from __future__ import annotations

from .cycles import (
    Cycle,
    concat,
    constant_speed,
    hill_out_and_back,
    stop_and_go,
    trapezoid,
)
from .model import (
    AIR_DENSITY,
    GRAVITY,
    MILES_PER_METER,
    MPH_PER_MPS,
    CycleResult,
    simulate,
)
from .params import (
    CLASS8_DIESEL,
    CLASS8_EV,
    PASSENGER_CAR_EV,
    PASSENGER_CAR_ICE,
    VehicleParams,
)

__all__ = [
    "AIR_DENSITY",
    "CLASS8_DIESEL",
    "CLASS8_EV",
    "Cycle",
    "CycleResult",
    "GRAVITY",
    "MILES_PER_METER",
    "MPH_PER_MPS",
    "PASSENGER_CAR_EV",
    "PASSENGER_CAR_ICE",
    "VehicleParams",
    "concat",
    "constant_speed",
    "hill_out_and_back",
    "simulate",
    "stop_and_go",
    "trapezoid",
]
