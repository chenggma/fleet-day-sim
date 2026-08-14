"""Drive-cycle containers and deterministic cycle builders.

A cycle is a fixed-timestep speed trace (m/s) with an optional per-step
road-grade trace (ratio, rise/run). All builders are deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .model import MILES_PER_METER


@dataclass
class Cycle:
    """Fixed-timestep drive cycle.

    Fields:
        dt: timestep in seconds; must be > 0.
        speeds: list of speeds in m/s, one per step; every speed must be
            >= 0 (the road-load force model is not sign-correct for
            reverse motion, and the LPSim kernel never reports negative
            speeds).
        grades: optional list of road grades (ratio, rise/run), same length
            as speeds; defaults to all-zero (flat road).

    Raises ValueError for dt <= 0, any negative speed, or a grades list
    whose length differs from speeds.
    """

    dt: float
    speeds: List[float]
    grades: Optional[List[float]] = None

    def __post_init__(self) -> None:
        if self.dt <= 0.0:
            raise ValueError("dt must be > 0, got %g" % self.dt)
        for i, v in enumerate(self.speeds):
            if v < 0.0:
                raise ValueError(
                    "speeds[%d] = %g is negative; speeds must be >= 0 "
                    "(the road-load model is not valid for reverse motion)"
                    % (i, v)
                )
        if self.grades is None:
            self.grades = [0.0] * len(self.speeds)
        if len(self.grades) != len(self.speeds):
            raise ValueError(
                "grades length %d != speeds length %d"
                % (len(self.grades), len(self.speeds))
            )

    @property
    def duration_s(self) -> float:
        """Total cycle duration in seconds: N samples * dt.

        Note the first sample carries a[0] = 0 by construction, so only
        N-1 intervals contain dynamics; the first sample is billed as one
        steady-state dt (right-endpoint convention, matching distance_m).
        """
        return len(self.speeds) * self.dt

    @property
    def distance_m(self) -> float:
        """Distance traveled in meters: right-endpoint sum of v*dt.

        This is deliberately the same discretization the energy model uses
        for per-step work (F * v[i] * dt), matching the LPSim CUDA
        kernel's per-second endpoint interface.  It differs from the
        trapezoid displacement implied by the backward-difference
        acceleration by O(a*dt) per step; keep dt <= 1 s for smooth
        traces (see roadload.model module docstring).
        """
        return sum(v * self.dt for v in self.speeds)

    @property
    def distance_miles(self) -> float:
        """Distance traveled in statute miles."""
        return self.distance_m * MILES_PER_METER


def constant_speed(
    v_mps: float, duration_s: float, grade: float = 0.0, dt: float = 1.0
) -> Cycle:
    """Constant speed v_mps (m/s) for duration_s seconds at a fixed grade.

    The step count is int(round(duration_s / dt)), so when dt does not
    divide duration_s the actual duration is rounded to the nearest
    multiple of dt (e.g. duration_s=10, dt=3 produces a 9 s cycle).
    """
    n = int(round(duration_s / dt))
    return Cycle(dt=dt, speeds=[v_mps] * n, grades=[grade] * n)


def trapezoid(
    v_peak: float,
    accel: float,
    decel: float,
    cruise_s: float,
    dwell_s: float,
    dt: float = 1.0,
    grade: float = 0.0,
) -> Cycle:
    """Trapezoidal speed profile: accelerate 0 -> v_peak at accel (m/s^2),
    cruise at v_peak for cruise_s seconds, decelerate to 0 at decel (m/s^2,
    given as a positive magnitude), then dwell stopped for dwell_s seconds.

    cruise_s and dwell_s are rounded to the nearest multiple of dt (same
    int(round(...)) convention as constant_speed).

    Raises ValueError unless v_peak >= 0, accel > 0 and decel > 0
    (non-positive rates would never reach v_peak / never stop).
    """
    if v_peak < 0.0:
        raise ValueError("v_peak must be >= 0, got %g" % v_peak)
    if accel <= 0.0:
        raise ValueError("accel must be > 0, got %g" % accel)
    if decel <= 0.0:
        raise ValueError("decel must be > 0 (positive magnitude), got %g"
                         % decel)
    speeds: List[float] = [0.0]
    v = 0.0
    while v < v_peak - 1e-12:
        v = min(v_peak, v + accel * dt)
        speeds.append(v)
    n_cruise = int(round(cruise_s / dt))
    speeds.extend([v_peak] * n_cruise)
    v = v_peak
    while v > 1e-12:
        v = max(0.0, v - decel * dt)
        speeds.append(v)
    n_dwell = int(round(dwell_s / dt))
    speeds.extend([0.0] * n_dwell)
    return Cycle(dt=dt, speeds=speeds, grades=[grade] * len(speeds))


def stop_and_go(
    v_peak: float,
    accel: float,
    decel: float,
    cruise_s: float,
    dwell_s: float,
    repeats: int,
    dt: float = 1.0,
    grade: float = 0.0,
) -> Cycle:
    """Repeats identical trapezoid() pulses back to back.

    Raises ValueError for the same invalid inputs as trapezoid()."""
    one = trapezoid(v_peak, accel, decel, cruise_s, dwell_s, dt=dt, grade=grade)
    return concat(*([one] * repeats))


def hill_out_and_back(v_mps: float, grade: float, seg_s: float, dt: float = 1.0) -> Cycle:
    """Climb at constant speed and +grade for seg_s seconds, then descend at
    -grade at the same speed for the same duration."""
    up = constant_speed(v_mps, seg_s, grade=grade, dt=dt)
    down = constant_speed(v_mps, seg_s, grade=-grade, dt=dt)
    return concat(up, down)


def concat(*cycles: Cycle) -> Cycle:
    """Concatenate cycles into one. All cycles must share the same dt."""
    if not cycles:
        raise ValueError("concat() requires at least one cycle")
    dt = cycles[0].dt
    speeds: List[float] = []
    grades: List[float] = []
    for c in cycles:
        if c.dt != dt:
            raise ValueError("concat() requires equal dt across cycles")
        speeds.extend(c.speeds)
        grades.extend(c.grades or [])
    return Cycle(dt=dt, speeds=speeds, grades=grades)
