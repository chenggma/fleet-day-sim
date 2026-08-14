"""Input specs (JSON) and their documented schemas.

All inputs are plain JSON so an operator can generate them from their own
systems. Times are "HH:MM" strings on a single operating day; the engine
works in minutes from midnight and allows spill past midnight (overnight
depot charging).

fleet.json
    {"trucks": [{"id": str, "powertrain": "diesel"|"ev",
                 "battery_kwh": float (ignored for diesel),
                 "depot": str location label}]}

schedule.json
    {"tasks_by_truck": {truck_id: [
        {"task_id": str, "origin": str, "dest": str,
         "earliest_start": "HH:MM",   # may not depart before this
         "latest_end": "HH:MM",       # late iff arrival > this
         "service_min": float}, ...ordered... ]}}

legs.json
    {"legs": [{"origin": str, "dest": str,
               "hour": int 0-23 or "*" (fallback for hours not listed),
               "distance_mi": float, "duration_min": float,
               "profile": str  # speed-profile ref: a normalized Demo B
                               # cycle name, e.g. "drayage_composite"
              }, ...]}
    Lookup is by (origin, dest, departure hour) with fallback to
    (origin, dest, "*"). Missing both is an error.

chargers.json
    {"sites": [{"site_id": str, "location": str location label,
                "n_plugs": int, "kw_per_plug": float}, ...],
     "notes": str (optional, e.g. provenance / scenario label)}

tariff.json  — see tariff.py docstring.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


def parse_hhmm(s: str) -> float:
    """'HH:MM' -> minutes from midnight (float)."""
    parts = s.split(":")
    if len(parts) != 2:
        raise ValueError("bad HH:MM time: %r" % (s,))
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 47 and 0 <= m <= 59):
        raise ValueError("bad HH:MM time: %r" % (s,))
    return float(h * 60 + m)


def fmt_hhmm(minutes: float) -> str:
    """Minutes from midnight -> 'HH:MM' (rounded to nearest minute)."""
    t = int(round(minutes))
    return "%02d:%02d" % (t // 60, t % 60)


@dataclass(frozen=True)
class Truck:
    id: str
    powertrain: str          # "diesel" | "ev"
    battery_kwh: float
    depot: str


@dataclass(frozen=True)
class Task:
    task_id: str
    origin: str
    dest: str
    earliest_start_min: float
    latest_end_min: float
    service_min: float


@dataclass(frozen=True)
class Leg:
    origin: str
    dest: str
    hour: object             # int or "*"
    distance_mi: float
    duration_min: float
    profile: str


@dataclass(frozen=True)
class ChargerSite:
    site_id: str
    location: str
    n_plugs: int
    kw_per_plug: float


class LegTable:
    """(origin, dest, hour) -> Leg with '*' fallback."""

    def __init__(self, legs: List[Leg]):
        self._by_key: Dict[Tuple[str, str, object], Leg] = {}
        for leg in legs:
            key = (leg.origin, leg.dest, leg.hour)
            if key in self._by_key:
                raise ValueError("duplicate leg key %r" % (key,))
            self._by_key[key] = leg

    def lookup(self, origin: str, dest: str, depart_min: float) -> Leg:
        hour = int(depart_min // 60) % 24
        leg = self._by_key.get((origin, dest, hour))
        if leg is None:
            leg = self._by_key.get((origin, dest, "*"))
        if leg is None:
            raise KeyError("no leg for %s -> %s (hour %d or '*')"
                           % (origin, dest, hour))
        return leg


def load_fleet(path: str) -> List[Truck]:
    with open(path) as fh:
        doc = json.load(fh)
    trucks = []
    for t in doc["trucks"]:
        pt = t["powertrain"]
        if pt not in ("diesel", "ev"):
            raise ValueError("truck %s: bad powertrain %r" % (t["id"], pt))
        trucks.append(Truck(id=t["id"], powertrain=pt,
                            battery_kwh=float(t.get("battery_kwh", 0.0)),
                            depot=t["depot"]))
    ids = [t.id for t in trucks]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate truck ids")
    return trucks


def load_schedule(path: str) -> Dict[str, List[Task]]:
    with open(path) as fh:
        doc = json.load(fh)
    out: Dict[str, List[Task]] = {}
    for truck_id, tasks in doc["tasks_by_truck"].items():
        lst = []
        for k in tasks:
            task = Task(task_id=k["task_id"], origin=k["origin"],
                        dest=k["dest"],
                        earliest_start_min=parse_hhmm(k["earliest_start"]),
                        latest_end_min=parse_hhmm(k["latest_end"]),
                        service_min=float(k["service_min"]))
            lst.append(task)
        for a, b in zip(lst, lst[1:]):
            if a.dest != b.origin:
                raise ValueError(
                    "truck %s: task chain broken (%s dest %s != %s origin %s)"
                    % (truck_id, a.task_id, a.dest, b.task_id, b.origin))
        out[truck_id] = lst
    return out


def load_legs(path: str) -> LegTable:
    with open(path) as fh:
        doc = json.load(fh)
    legs = []
    for e in doc["legs"]:
        hour = e["hour"]
        if hour != "*":
            hour = int(hour)
            if not 0 <= hour <= 23:
                raise ValueError("bad hour %r" % (hour,))
        legs.append(Leg(origin=e["origin"], dest=e["dest"], hour=hour,
                        distance_mi=float(e["distance_mi"]),
                        duration_min=float(e["duration_min"]),
                        profile=e["profile"]))
    return LegTable(legs)


def load_chargers(path: str) -> List[ChargerSite]:
    with open(path) as fh:
        doc = json.load(fh)
    sites = []
    for s in doc["sites"]:
        sites.append(ChargerSite(site_id=s["site_id"], location=s["location"],
                                 n_plugs=int(s["n_plugs"]),
                                 kw_per_plug=float(s["kw_per_plug"])))
    ids = [s.site_id for s in sites]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate site ids")
    return sites
