"""TOU tariff engine (SCE TOU-EV-style structure).

tariff.json schema:
    {"name": str, "source": str,
     "utility": str,
     "customer_charge_usd_month": {"value": float, "status": str},
     "demand_usd_per_kw_month":   {"value": float, "status": str},
     "windows": {
        "<season>": {            # e.g. "summer", "winter"
           "months": [int...],   # calendar months in the season
           "<day_type>": [       # "weekday" | "weekend_holiday"
              {"name": str, "start": "HH:MM", "end": "HH:MM",
               "energy_usd_per_kwh": {"value": float, "status": str}},
              ...]}}}

Windows are half-open [start, end) within one day, must not overlap and
must cover the full 24 h (wrap a period by listing two windows with the
same name). Every priced value carries a "status" string: values
transcribed from the CPUC-filed schedule PDF are
"REAL-TRANSCRIBED - <PDF page citation>"; anything unverified is
"PLACEHOLDER - confirm against SCE tariff book" and consumers must
surface that caveat. Optional top-level keys "as_of" (effective date)
and "status_label" (short provenance label, surfaced by
Tariff.status_label()) let outputs print where the dollars came from.

The engine bills a single operating day under one (season, day_type)
pair chosen in SimConfig; charging that spills past midnight is billed
by minute-of-day modulo 24 h under the same day type (documented
simplification for a one-day simulation).
"""

from __future__ import annotations

import json
from typing import Dict, List, Tuple

from .schemas import parse_hhmm


class Tariff:
    def __init__(self, doc: dict):
        self.doc = doc
        self.name = doc["name"]
        self.source = doc.get("source", "")
        self.as_of = doc.get("as_of", "")
        self.customer_charge = doc["customer_charge_usd_month"]
        self.demand = doc["demand_usd_per_kw_month"]
        self._windows: Dict[Tuple[str, str], List[dict]] = {}
        for season, sdoc in doc["windows"].items():
            for day_type, wins in sdoc.items():
                if day_type == "months":
                    continue
                parsed = []
                for w in wins:
                    a, b = parse_hhmm(w["start"]), parse_hhmm(w["end"])
                    if b == 0.0:
                        b = 1440.0
                    if not (0 <= a < b <= 1440):
                        raise ValueError("bad window %r" % (w,))
                    parsed.append({"name": w["name"], "start": a, "end": b,
                                   "rate": w["energy_usd_per_kwh"]})
                parsed.sort(key=lambda w: w["start"])
                cursor = 0.0
                for w in parsed:
                    if w["start"] != cursor:
                        raise ValueError(
                            "windows for %s/%s do not tile 24h (gap/overlap "
                            "at %g min)" % (season, day_type, cursor))
                    cursor = w["end"]
                if cursor != 1440.0:
                    raise ValueError("windows for %s/%s end at %g min, not "
                                     "1440" % (season, day_type, cursor))
                self._windows[(season, day_type)] = parsed

    @classmethod
    def from_json(cls, path: str) -> "Tariff":
        with open(path) as fh:
            return cls(json.load(fh))

    def windows(self, season: str, day_type: str) -> List[dict]:
        key = (season, day_type)
        if key not in self._windows:
            raise KeyError("no tariff windows for %r" % (key,))
        return self._windows[key]

    def period_at(self, season: str, day_type: str, minute: float) -> dict:
        m = minute % 1440.0
        for w in self.windows(season, day_type):
            if w["start"] <= m < w["end"]:
                return w
        raise AssertionError("unreachable: windows tile 24h")

    def interval_energy_cost(self, season: str, day_type: str,
                             start_min: float, end_min: float,
                             grid_kw: float):
        """Cost of drawing constant grid_kw over [start_min, end_min).

        -> (usd, {period_name: kwh}) split exactly at TOU boundaries.
        """
        if end_min < start_min:
            raise ValueError("end before start")
        usd = 0.0
        kwh_by_period: Dict[str, float] = {}
        t = start_min
        while t < end_min - 1e-9:
            w = self.period_at(season, day_type, t)
            # minutes until this window ends (in absolute time)
            day_base = (t // 1440.0) * 1440.0
            win_end_abs = day_base + w["end"]
            seg_end = min(end_min, win_end_abs)
            hours = (seg_end - t) / 60.0
            kwh = grid_kw * hours
            usd += kwh * float(w["rate"]["value"])
            kwh_by_period[w["name"]] = kwh_by_period.get(w["name"], 0.0) + kwh
            t = seg_end
        return usd, kwh_by_period

    def demand_charge(self, max_grid_kw: float) -> float:
        """Monthly facilities-related demand charge for a peak of max_grid_kw."""
        return max_grid_kw * float(self.demand["value"])

    def status_label(self) -> str:
        """Short provenance label for headers/CSV comments.

        PLACEHOLDER wins if ANY value is still unverified; otherwise the
        JSON's own status_label (e.g. "REAL-TRANSCRIBED (...)"), so a
        provenance label follows the dollars into every output.
        """
        if self.placeholder_notes():
            return "PLACEHOLDER"
        return self.doc.get("status_label", "UNLABELED")

    def placeholder_notes(self) -> List[str]:
        """All value statuses that are not verified, for caveat printing."""
        notes = []
        seen = set()

        def check(label, obj):
            status = obj.get("status", "")
            if "PLACEHOLDER" in status.upper() or "ASSUMED" in status.upper():
                key = (label, status)
                if key not in seen:
                    seen.add(key)
                    notes.append("%s: %s" % (label, status))

        check("customer_charge_usd_month", self.customer_charge)
        check("demand_usd_per_kw_month", self.demand)
        for (season, day_type), wins in sorted(self._windows.items()):
            for w in wins:
                check("energy %s/%s/%s" % (season, day_type, w["name"]),
                      w["rate"])
        return notes
