"""fleetops - discrete-event fleet-day simulator.

Stdlib-only discrete-event day simulator on top of the roadload energy
model: fleet spec + schedules + legs + charger sites + TOU tariff in,
per-truck timelines, completion rate, energy, cost breakdown, and queue
statistics out.

Calibration status: the roadload presets are UNCALIBRATED (typical
magnitude, FASTSim-cross-validated trends); every scenario shipped here
is REPRESENTATIVE, not customer data. Tariff rate values that could not
be verified against SCE's tariff book are labeled PLACEHOLDER and the
demo output prints that caveat.
"""

from __future__ import annotations

from .schemas import (
    ChargerSite,
    Leg,
    LegTable,
    Task,
    Truck,
    load_chargers,
    load_fleet,
    load_legs,
    load_schedule,
)
from .tariff import Tariff
from .profiles import ProfileLibrary, NORMALIZED_CYCLE_DIR
from .engine import FleetDaySim, SimConfig
from .report import fleet_summary_lines, write_timeline_csv, line_chart_svg

__all__ = [
    "ChargerSite",
    "FleetDaySim",
    "Leg",
    "LegTable",
    "NORMALIZED_CYCLE_DIR",
    "ProfileLibrary",
    "SimConfig",
    "Tariff",
    "Task",
    "Truck",
    "fleet_summary_lines",
    "line_chart_svg",
    "load_chargers",
    "load_fleet",
    "load_legs",
    "load_schedule",
    "write_timeline_csv",
]
