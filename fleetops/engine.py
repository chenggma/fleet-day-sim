"""Discrete-event day simulation of a truck fleet.

Event loop: a heapq of (time_min, seq, kind, payload) with a strictly
increasing sequence number as tie-breaker, so ordering is total and the
run is deterministic (no RNG anywhere in the engine). Trucks are state
machines that interact only through charger sites; each site is a FIFO
queue (collections.deque) over a fixed number of plugs.

Charging model (assumptions labeled):
  - battery-side power = min(site kw_per_plug, PACK_LIMIT_KW=350)
    [assumed pack charge-acceptance limit];
  - grid-side power = battery power / CHARGER_EFF (0.90, ASSUMED);
  - OPTIONAL CC-CV taper, DEFAULT OFF (TAPER_ENABLED): with it off the
    pack holds peak power to 100% SOC, which is physically wrong but is
    what every shipped number was produced under; with it on, power is
    flat to TAPER_KNEE_SOC_FRAC then ramps linearly to TAPER_END_KW_FRAC
    of peak at 100% SOC and charge durations are the closed-form
    integral of dSOC/P(SOC). Both parameters are ASSUMED-RANGE with no
    measured basis - see charge_duration_min;
  - charge-when-below-reserve policy: before departing a leg, an EV that
    would land below reserve_soc_frac charges at the current location's
    site (if any) up to target_soc_frac; if the leg is infeasible
    (SOC would go negative) and no site is present, the truck aborts its
    remaining tasks and returns to its depot if it can reach it
    ("returned_low_soc"), else it is "stranded";
  - FALLBACK (soft reserve): if no site is present but the leg is
    feasible (SOC stays >= 0), the truck PROCEEDS below the reserve;
    the drive row's status carries a "_below_reserve" suffix;
  - after the last task, an EV at a depot with a site tops back up to
    target_soc_frac (overnight charge, billed like any other charge);
  - charging dispatch is selected by SimConfig.charge_policy:
      * "naive_greedy" (default; legacy alias "greedy") — the original
        policy described above: charge immediately when the next leg
        would land below reserve, only at the current location, no
        TOU awareness. It is the intentionally-simple baseline an
        optimizer should beat; all previously published numbers used it.
      * "smart_baseline" — a deterministic rule-based HEURISTIC
        BASELINE (its role is bracketing [naive, smart], NOT
        optimality): (a) opportunity charging: during a task-gap or
        depot dwell, if SOC < smart_opportunity_soc_frac and a plug is
        free and the start is off-peak, charge up to what fits in the
        gap; (b) TOU awareness: the overnight top-up (no next task, so
        slack is unbounded) is shifted to the earliest start whose whole
        interval avoids the "on_peak" tariff window; required mid-day
        charges have no slack in the shipped schedules and start
        immediately; (c) strict reserve (smart_reserve_soc_frac): a leg
        chain predicted (via the leg-energy table) to land below the
        reserve before the next directly-chargeable location triggers a
        charge stop first — at the current location's site, or via a
        DETOUR to the nearest location with a site reachable by legs in
        both directions ("detour_to_charge"/"detour_return" rows). The
        lookahead prices each leg at its predicted departure time
        (advancing by leg duration + service and clamping to each
        task's earliest_start, so hour-dependent legs are priced at the
        hour they would actually run); it is a best-effort PREDICTION,
        not a hard guarantee — charge/queue delays after the prediction
        can still shift actual departure hours. If even a full pack
        cannot keep the chain above reserve, or no charger site is
        reachable along the chain, the truck proceeds on feasible legs
        and rows may carry "_below_reserve" (after the inserted charge
        stop whenever one was possible);
  - if the simulation horizon (max_time_min) cuts a charge short, the
    billing interval is truncated at the horizon, the truck is credited
    pro-rata battery energy, and explicit *_at_horizon rows/statuses are
    emitted (see _finalize_horizon).

Lateness: a task is late iff arrival at task.dest > task.latest_end.
Tasks not driven (aborted/stranded) count as incomplete.
"""

from __future__ import annotations

import heapq
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .profiles import ProfileLibrary
from .schemas import ChargerSite, LegTable, Task, Truck, fmt_hhmm
from .tariff import Tariff

PACK_LIMIT_KW = 350.0      # ASSUMED pack charge-acceptance limit
CHARGER_EFF = 0.90         # ASSUMED - label carried into outputs

# ---- CC-CV charge taper (ASSUMED-RANGE, DEFAULT OFF) -------------------
# Set the same way CHARGER_EFF is: a caller (run_request, the UQ harness)
# assigns fleetops.engine.TAPER_ENABLED for the duration of a run and
# restores it afterwards. Default False so every previously published
# number and committed CSV reproduces bit-for-bit.
TAPER_ENABLED = False
TAPER_KNEE_SOC_FRAC = 0.80   # ASSUMED-RANGE - see charge_duration_min
TAPER_END_KW_FRAC = 0.35     # ASSUMED-RANGE - power at 100% SOC / peak


def _taper_params(knee, end_frac):
    knee = TAPER_KNEE_SOC_FRAC if knee is None else float(knee)
    end = TAPER_END_KW_FRAC if end_frac is None else float(end_frac)
    if not 0.0 <= knee < 1.0:
        raise ValueError("taper knee_soc_frac must be in [0, 1): %r" % knee)
    if not 0.0 < end <= 1.0:
        raise ValueError("taper_end_kw_frac must be in (0, 1]: %r" % end)
    return knee, end


def taper_power_frac(soc_frac, knee=None, end_frac=None):
    """Battery-side power as a fraction of the plug/pack peak at `soc_frac`.

    Two-segment model: flat at 1.0 up to the knee, then LINEAR down to
    `end_frac` at 100% SOC. ASSUMED-RANGE: the shape and both parameters
    are assumptions, not measurements - see charge_duration_min.
    """
    knee, end = _taper_params(knee, end_frac)
    s = min(max(float(soc_frac), 0.0), 1.0)
    if s <= knee:
        return 1.0
    return 1.0 - (1.0 - end) * (s - knee) / (1.0 - knee)


def _taper_time_h(s_lo, s_hi, battery_kwh, batt_kw, knee, end):
    """Closed-form hours to move SOC from s_lo to s_hi (both in [0, 1]).

    int_{s_lo}^{s_hi} E ds / P(s) with P piecewise (flat, linear): the
    flat part is E ds / P0, the linear part integrates to a logarithm.
    No numerical quadrature, no RNG - the result is exact and
    deterministic for the stated P(s).
    """
    if s_hi <= s_lo:
        return 0.0
    t = 0.0
    cc_hi = min(s_hi, knee)
    if cc_hi > s_lo:
        t += (cc_hi - s_lo) * battery_kwh / batt_kw
    a = max(s_lo, knee)
    if s_hi > a:
        k = (1.0 - end) / (1.0 - knee)
        if k <= 1e-12:            # end_frac == 1.0 degenerates to no taper
            t += (s_hi - a) * battery_kwh / batt_kw
        else:
            t += (battery_kwh / (batt_kw * k)) * math.log(
                (1.0 - k * (a - knee)) / (1.0 - k * (s_hi - knee)))
    return t


def charge_duration_min(add_kwh, batt_kw, battery_kwh, soc_start_frac,
                        enabled=None, knee=None, end_frac=None):
    """Minutes to put `add_kwh` into a pack starting at `soc_start_frac`.

    enabled=None reads the module constant TAPER_ENABLED (default False).
    With the taper OFF this returns exactly the legacy constant-power
    expression `add_kwh / batt_kw * 60.0` - bit-for-bit, so shipped
    results are unchanged. With it ON the duration is the closed-form
    integral of dSOC / P(SOC) over the charged SOC window.

    ASSUMED-RANGE MODEL - NO MEASURED BASIS. Real Class-8 packs cannot
    hold peak power to 100% SOC (the constant-power model they replace
    is the more wrong of the two), but the knee position, the linear
    shape and the end-of-charge power fraction here are assumptions with
    no telemetry or OEM charge curve behind them. Calibrating them needs
    per-session charger/telemetry power traces or a manufacturer charge
    curve: that is an open G1/G2 data gap, and any result produced with
    the taper on is capped at the ASSUMED-RANGE provenance label.

    Direction, if the taper is real: occupancy per kWh only ever goes UP
    relative to the constant-power model, never down.
    """
    on = TAPER_ENABLED if enabled is None else bool(enabled)
    if not on:
        return add_kwh / batt_kw * 60.0
    knee, end = _taper_params(knee, end_frac)
    if add_kwh <= 0.0 or battery_kwh <= 0.0:
        return add_kwh / batt_kw * 60.0
    s0 = min(max(float(soc_start_frac), 0.0), 1.0)
    s1 = s0 + add_kwh / battery_kwh
    h = _taper_time_h(s0, min(s1, 1.0), battery_kwh, batt_kw, knee, end)
    if s1 > 1.0:
        # Defensive: a caller asked for more than the pack holds. Bill the
        # overshoot at the end-of-taper power instead of extrapolating the
        # ramp past 100% SOC, where it would cross zero and blow up.
        h += (s1 - 1.0) * battery_kwh / (batt_kw * end)
    return h * 60.0


def charge_energy_in_min(dur_min, batt_kw, battery_kwh, soc_start_frac,
                         enabled=None, knee=None, end_frac=None):
    """Inverse of charge_duration_min: kWh delivered in `dur_min`.

    Used for opportunity charging (how much fits in a task gap) and for
    crediting a charge the simulation horizon cuts short. With the taper
    off this is the legacy `dur_min / 60.0 * batt_kw`. Same ASSUMED-RANGE
    caveats as charge_duration_min.
    """
    on = TAPER_ENABLED if enabled is None else bool(enabled)
    if not on:
        return dur_min / 60.0 * batt_kw
    knee, end = _taper_params(knee, end_frac)
    if dur_min <= 0.0 or battery_kwh <= 0.0:
        return dur_min / 60.0 * batt_kw
    s0 = min(max(float(soc_start_frac), 0.0), 1.0)
    t = dur_min / 60.0
    s = s0
    if s0 < knee:
        t_cc = (knee - s0) * battery_kwh / batt_kw
        if t <= t_cc:
            return t * batt_kw
        t -= t_cc
        s = knee
    k = (1.0 - end) / (1.0 - knee)
    if k <= 1e-12:
        s = min(1.0, s + t * batt_kw / battery_kwh)
    else:
        u = 1.0 - k * (s - knee)
        s = min(1.0, knee + (1.0 - u * math.exp(
            -t * batt_kw * k / battery_kwh)) / k)
    return (s - s0) * battery_kwh


@dataclass
class SimConfig:
    season: str = "summer"          # matched to the June Demo C days
    day_type: str = "weekday"
    reserve_soc_frac: float = 0.15  # ASSUMED
    target_soc_frac: float = 0.90   # ASSUMED (start-of-day and charge target)
    # Diesel price: run_day.default_sim_config() overrides these from
    # fleetops/data/diesel_price_ca_eia.json (REAL-EIA, with as_of week
    # and source). The defaults below are the DOCUMENTED FALLBACK when
    # that file is absent/unreadable: the old ASSUMED $5.00/gal.
    diesel_usd_per_gal: float = 5.00
    diesel_price_as_of: str = ""    # e.g. "2026-07-20" (EIA survey Monday)
    diesel_price_source: str = ""   # e.g. EIA series URL
    diesel_price_status: str = "ASSUMED - not a quoted price"
    day_start_min: float = 240.0    # trucks exist from 04:00
    max_time_min: float = 2880.0    # hard stop at +48 h (safety)
    # charge_policy: "naive_greedy" (default) is the intentionally-simple
    # baseline an optimizer should beat — kept as the default so all
    # previously published numbers remain reproducible. "greedy" is
    # accepted as a legacy alias. "smart_baseline" is a deterministic
    # rule-based HEURISTIC BASELINE (bracketing, not optimality) — see
    # the module docstring.
    charge_policy: str = "naive_greedy"
    smart_reserve_soc_frac: float = 0.20      # ASSUMED (smart_baseline only)
    smart_opportunity_soc_frac: float = 0.80  # ASSUMED (smart_baseline only)


@dataclass
class _SiteState:
    site: ChargerSite
    busy: int = 0
    queue: deque = field(default_factory=deque)
    intervals: List[tuple] = field(default_factory=list)  # (start,end,grid_kw)


@dataclass
class _TruckState:
    truck: Truck
    tasks: List[Task]
    soc_kwh: float = 0.0
    loc: str = ""
    next_task: int = 0
    done: bool = False
    waiting: bool = False       # queued or plugged in at a site
    phase: str = "tasks"        # "tasks" | "overnight"
    status: str = "ok"          # ok | returned_low_soc | stranded
    kwh_used: float = 0.0       # battery kWh consumed driving
    kwh_charged: float = 0.0    # battery kWh recharged
    gal_used: float = 0.0
    min_soc_frac: float = 1.0
    queue_wait_min: float = 0.0
    rows: List[dict] = field(default_factory=list)
    # smart_baseline bookkeeping (unused by naive_greedy)
    detour_home: Optional[str] = None   # task location to return to
    detour_charged: bool = False
    charge_tried_task: int = -1         # loop guard: index already charged for


class FleetDaySim:
    def __init__(self, fleet: List[Truck], schedule: Dict[str, List[Task]],
                 legs: LegTable, sites: List[ChargerSite], tariff: Tariff,
                 profiles: Optional[ProfileLibrary] = None,
                 config: Optional[SimConfig] = None):
        self.legs = legs
        self.tariff = tariff
        self.profiles = profiles or ProfileLibrary()
        self.cfg = config or SimConfig()
        policy = self.cfg.charge_policy
        if policy == "greedy":          # legacy alias, kept for old configs
            policy = "naive_greedy"
        if policy not in ("naive_greedy", "smart_baseline"):
            raise ValueError("unknown charge_policy %r"
                             % (self.cfg.charge_policy,))
        self._policy = policy
        self.sites = {s.site_id: _SiteState(s) for s in sites}
        self.sites_by_loc: Dict[str, List[_SiteState]] = {}
        for sid in sorted(self.sites):
            st = self.sites[sid]
            self.sites_by_loc.setdefault(st.site.location, []).append(st)
        self.trucks: Dict[str, _TruckState] = {}
        for t in fleet:
            tasks = schedule.get(t.id, [])
            st = _TruckState(truck=t, tasks=tasks)
            st.loc = tasks[0].origin if tasks else t.depot
            if t.powertrain == "ev":
                st.soc_kwh = t.battery_kwh * self.cfg.target_soc_frac
            self.trucks[t.id] = st
        self._heap: List[tuple] = []
        self._seq = 0
        self._ran = False

    # ---- event plumbing ------------------------------------------------
    def _push(self, time_min: float, kind: str, payload) -> None:
        self._seq += 1
        heapq.heappush(self._heap, (time_min, self._seq, kind, payload))

    def run(self) -> None:
        if self._ran:
            raise RuntimeError("run() may be called once")
        self._ran = True
        for tid in sorted(self.trucks):
            ts = self.trucks[tid]
            if not ts.tasks:
                ts.done = True
                continue
            t0 = max(self.cfg.day_start_min, ts.tasks[0].earliest_start_min)
            self._push(t0, "truck", tid)
        while self._heap:
            time_min, _seq, kind, payload = heapq.heappop(self._heap)
            if time_min > self.cfg.max_time_min:
                # push back unprocessed so _finalize_horizon can see it
                heapq.heappush(self._heap, (time_min, _seq, kind, payload))
                break
            if kind == "truck":
                self._advance(self.trucks[payload], time_min)
            elif kind == "charge_done":
                self._charge_done(time_min, *payload)
        self._finalize_horizon()

    def _finalize_horizon(self) -> None:
        """Reconcile in-flight state when the horizon cuts the run short.

        Without this, a charge whose charge_done lies past max_time_min
        would be billed in full (possibly hundreds of hours) while the
        truck never receives the energy, silently breaking the
        grid = battery / CHARGER_EFF invariant, and the truck would end
        waiting=True with status "ok" and no explanation. No-op when the
        day completes normally (heap drained, nothing queued).
        """
        horizon = self.cfg.max_time_min
        # 1. charges still in progress: credit pro-rata battery energy up
        #    to the horizon and emit an explicit truncation row.
        for time_min, _seq, kind, payload in sorted(self._heap):
            if kind != "charge_done":
                continue
            tid, site_id, started, add_kwh, grid_kw, _waited, taper = payload
            ts = self.trucks[tid]
            site = self.sites[site_id]
            if taper is None:
                frac = 0.0
                if time_min > started:
                    frac = max(0.0, min(1.0, (horizon - started)
                                        / (time_min - started)))
                got = add_kwh * frac
            else:
                soc0, batt_kw, batt_e = taper
                got = min(add_kwh, max(0.0, charge_energy_in_min(
                    horizon - started, batt_kw, batt_e, soc0)))
                # Tapered delivery is front-loaded, so a time-pro-rata
                # share of the session average would not equal `got`:
                # re-price the truncated interval at its own average or
                # the grid = battery / CHARGER_EFF invariant breaks here.
                self._retruncate_interval(site, started, time_min, grid_kw,
                                          got, horizon)
            ts.soc_kwh += got
            ts.kwh_charged += got
            ts.waiting = False
            ts.rows.append({
                "event": "charge_truncated_at_horizon", "task_id": "",
                "start_min": started, "end_min": horizon,
                "origin": site.site.location, "dest": site.site.location,
                "distance_mi": 0.0, "profile": site_id,
                "energy_kwh": got, "fuel_gal": 0.0,
                "soc_frac_after": ts.soc_kwh / ts.truck.battery_kwh,
                "status": "sim_horizon_reached",
            })
            site.busy -= 1
        self._heap = []
        # 2. truncate billing intervals at the horizon (matches the energy
        #    actually credited above; intervals ending before it unchanged)
        for sid in sorted(self.sites):
            st = self.sites[sid]
            st.intervals = [(a, min(b, horizon), kw)
                            for (a, b, kw) in st.intervals if a < horizon]
        # 3. trucks still queued at a full site: count the wait honestly
        #    and emit an explicit row.
        for sid in sorted(self.sites):
            st = self.sites[sid]
            while st.queue:
                tid, _kwh, enq = st.queue.popleft()
                ts = self.trucks[tid]
                ts.queue_wait_min += max(0.0, horizon - enq)
                ts.waiting = False
                ts.rows.append({
                    "event": "queue_timeout_at_horizon", "task_id": "",
                    "start_min": enq, "end_min": horizon,
                    "origin": st.site.location, "dest": st.site.location,
                    "distance_mi": 0.0, "profile": sid, "energy_kwh": 0.0,
                    "fuel_gal": 0.0,
                    "soc_frac_after": ts.soc_kwh / ts.truck.battery_kwh,
                    "status": "sim_horizon_reached",
                })
        # 4. any truck not done gets a loud status instead of silent "ok"
        for tid in sorted(self.trucks):
            ts = self.trucks[tid]
            if ts.done:
                continue
            if ts.next_task < len(ts.tasks):
                self._mark_remaining_incomplete(ts, horizon,
                                                "sim_horizon_reached")
            if ts.status == "ok":
                ts.status = "incomplete_at_horizon"
            ts.done = True

    @staticmethod
    def _retruncate_interval(site: _SiteState, started: float,
                             orig_end: float, grid_kw: float,
                             got_kwh: float, horizon: float) -> None:
        """Rewrite an in-flight tapered session's billing interval so it
        ends at the horizon and carries the average grid power of the
        energy actually credited. Matches the exact (start, end, kw)
        triple _start_charge wrote; two simultaneous identical sessions at
        one site are interchangeable, so taking the first match is safe."""
        elapsed_h = (horizon - started) / 60.0
        for i, iv in enumerate(site.intervals):
            if iv == (started, orig_end, grid_kw):
                kw = (got_kwh / CHARGER_EFF) / elapsed_h if elapsed_h > 0.0 \
                    else 0.0
                site.intervals[i] = (started, horizon, kw)
                return

    # ---- truck state machine -------------------------------------------
    def _advance(self, ts: _TruckState, now: float) -> None:
        if ts.done or ts.waiting:
            return
        if self._policy == "smart_baseline":
            self._advance_smart(ts, now)
        else:
            self._advance_naive(ts, now)

    def _advance_naive(self, ts: _TruckState, now: float) -> None:
        if ts.next_task >= len(ts.tasks):
            self._maybe_overnight_charge(ts, now)
            return
        task = ts.tasks[ts.next_task]
        if now < task.earliest_start_min:
            self._push(task.earliest_start_min, "truck", ts.truck.id)
            return
        leg = self.legs.lookup(task.origin, task.dest, now)
        truck = ts.truck
        if truck.powertrain == "ev":
            need_kwh, _ = self.profiles.leg_energy(leg.profile,
                                                   leg.distance_mi, "ev")
            reserve = self.cfg.reserve_soc_frac * truck.battery_kwh
            if ts.soc_kwh - need_kwh < reserve:
                site = self._pick_site(ts.loc)
                if site is not None:
                    target = self.cfg.target_soc_frac * truck.battery_kwh
                    want = max(target, need_kwh + reserve)
                    want = min(want, truck.battery_kwh)
                    add = want - ts.soc_kwh
                    if add > 1e-9:
                        self._request_charge(ts, site, now, add)
                        return
                    if ts.soc_kwh - need_kwh < 0.0:
                        # even a full pack cannot make this leg
                        self._abort_low_soc(ts, now)
                        return
                elif ts.soc_kwh - need_kwh < 0.0:
                    self._abort_low_soc(ts, now)
                    return
                # else: dips below reserve but feasible -> proceed
        self._drive(ts, task, leg, now)

    def _drive(self, ts: _TruckState, task: Task, leg, depart: float) -> None:
        arrive = depart + leg.duration_min
        truck = ts.truck
        kwh = gal = 0.0
        if truck.powertrain == "ev":
            kwh, _ = self.profiles.leg_energy(leg.profile, leg.distance_mi,
                                              "ev")
            ts.soc_kwh -= kwh
            ts.kwh_used += kwh
            ts.min_soc_frac = min(ts.min_soc_frac,
                                  ts.soc_kwh / truck.battery_kwh)
        else:
            gal, _ = self.profiles.leg_energy(leg.profile, leg.distance_mi,
                                              "diesel")
            ts.gal_used += gal
        late = arrive > task.latest_end_min
        status = "late" if late else "on_time"
        if (truck.powertrain == "ev"
                and ts.soc_kwh / truck.battery_kwh
                < self._reserve_frac()):
            # feasible-but-below-reserve fallback taken (see module
            # docstring): flag it at row level instead of only in the
            # aggregate fleet_min_soc_frac
            status += "_below_reserve"
        ts.rows.append({
            "event": "drive", "task_id": task.task_id,
            "start_min": depart, "end_min": arrive,
            "origin": task.origin, "dest": task.dest,
            "distance_mi": leg.distance_mi, "profile": leg.profile,
            "energy_kwh": kwh, "fuel_gal": gal,
            "soc_frac_after": (ts.soc_kwh / truck.battery_kwh
                               if truck.powertrain == "ev" else ""),
            "status": status,
        })
        ts.loc = task.dest
        end = arrive + task.service_min
        if task.service_min > 0:
            ts.rows.append({
                "event": "service", "task_id": task.task_id,
                "start_min": arrive, "end_min": end,
                "origin": task.dest, "dest": task.dest,
                "distance_mi": 0.0, "profile": "", "energy_kwh": 0.0,
                "fuel_gal": 0.0,
                "soc_frac_after": (ts.soc_kwh / truck.battery_kwh
                                   if truck.powertrain == "ev" else ""),
                "status": "",
            })
        ts.next_task += 1
        self._push(end, "truck", ts.truck.id)

    def _abort_low_soc(self, ts: _TruckState, now: float) -> None:
        """EV cannot make the next leg and has no charger here."""
        depot = ts.truck.depot
        try:
            leg = self.legs.lookup(ts.loc, depot, now)
        except KeyError:
            leg = None
        can_reach = False
        if leg is not None and ts.loc != depot:
            kwh, _ = self.profiles.leg_energy(leg.profile, leg.distance_mi,
                                              "ev")
            can_reach = ts.soc_kwh - kwh >= 0.0
        if ts.loc == depot:
            # at depot with no charger: just stop here
            ts.status = "returned_low_soc"
            self._mark_remaining_incomplete(ts, now, "aborted_low_soc")
            ts.phase = "overnight"
            self._push(now, "truck", ts.truck.id)
            return
        if can_reach:
            ts.status = "returned_low_soc"
            self._mark_remaining_incomplete(ts, now, "aborted_low_soc")
            arrive = now + leg.duration_min
            kwh, _ = self.profiles.leg_energy(leg.profile, leg.distance_mi,
                                              "ev")
            ts.soc_kwh -= kwh
            ts.kwh_used += kwh
            ts.min_soc_frac = min(ts.min_soc_frac,
                                  ts.soc_kwh / ts.truck.battery_kwh)
            ts.rows.append({
                "event": "deadhead_to_depot", "task_id": "",
                "start_min": now, "end_min": arrive,
                "origin": ts.loc, "dest": depot,
                "distance_mi": leg.distance_mi, "profile": leg.profile,
                "energy_kwh": kwh, "fuel_gal": 0.0,
                "soc_frac_after": ts.soc_kwh / ts.truck.battery_kwh,
                "status": "returned_low_soc",
            })
            ts.loc = depot
            ts.phase = "overnight"
            self._push(arrive, "truck", ts.truck.id)
        else:
            ts.status = "stranded"
            self._mark_remaining_incomplete(ts, now, "stranded")
            ts.rows.append({
                "event": "stranded", "task_id": "",
                "start_min": now, "end_min": now,
                "origin": ts.loc, "dest": ts.loc,
                "distance_mi": 0.0, "profile": "", "energy_kwh": 0.0,
                "fuel_gal": 0.0,
                "soc_frac_after": ts.soc_kwh / ts.truck.battery_kwh,
                "status": "stranded",
            })
            ts.done = True

    def _mark_remaining_incomplete(self, ts: _TruckState, now: float,
                                   why: str) -> None:
        for task in ts.tasks[ts.next_task:]:
            ts.rows.append({
                "event": "task_not_run", "task_id": task.task_id,
                "start_min": now, "end_min": now,
                "origin": task.origin, "dest": task.dest,
                "distance_mi": 0.0, "profile": "", "energy_kwh": 0.0,
                "fuel_gal": 0.0, "soc_frac_after": "",
                "status": why,
            })
        ts.next_task = len(ts.tasks)

    def _maybe_overnight_charge(self, ts: _TruckState, now: float) -> None:
        truck = ts.truck
        if (truck.powertrain == "ev" and ts.loc == truck.depot
                and ts.phase != "overnight_done"):
            target = self.cfg.target_soc_frac * truck.battery_kwh
            add = target - ts.soc_kwh
            site = self._pick_site(ts.loc)
            if add > 1e-9 and site is not None:
                ts.phase = "overnight_done"
                self._request_charge(ts, site, now, add)
                return
        ts.done = True

    # ---- smart_baseline policy (HEURISTIC BASELINE, see module docstring)
    def _reserve_frac(self) -> float:
        if self._policy == "smart_baseline":
            return self.cfg.smart_reserve_soc_frac
        return self.cfg.reserve_soc_frac

    def _onpeak_windows(self) -> List[dict]:
        try:
            wins = self.tariff.windows(self.cfg.season, self.cfg.day_type)
        except KeyError:
            return []
        return [w for w in wins if w["name"] == "on_peak"]

    def _first_onpeak_overlap_end(self, a: float, b: float):
        """Earliest absolute end of an on-peak window overlapping [a, b),
        or None if the interval avoids on-peak entirely."""
        best = None
        for w in self._onpeak_windows():
            for day in range(int(a // 1440.0), int(b // 1440.0) + 1):
                base = day * 1440.0
                s, e = base + w["start"], base + w["end"]
                if s < b and a < e:
                    if best is None or e < best:
                        best = e
        return best

    def _shift_charge_start(self, now: float, dur_min: float) -> float:
        """Earliest start >= now whose whole charge interval avoids
        on-peak; returns now if it already does (or no on_peak window)."""
        s = now
        for _ in range(8):
            e = self._first_onpeak_overlap_end(s, s + dur_min)
            if e is None:
                return s
            s = e
        return now   # give up (pathological window layout)

    def _detour_candidate(self, loc: str, now: float):
        """Nearest-by-energy location with a charger site reachable from
        loc by legs in BOTH directions -> (loc, out_leg, out_kwh) or None.
        Deterministic: min energy, tie-broken by location name."""
        best = None
        for site_loc in sorted(self.sites_by_loc):
            if site_loc == loc:
                continue
            try:
                out = self.legs.lookup(loc, site_loc, now)
                self.legs.lookup(site_loc, loc, now)
            except KeyError:
                continue
            kwh, _ = self.profiles.leg_energy(out.profile, out.distance_mi,
                                              "ev")
            if best is None or (kwh, site_loc) < (best[2], best[0]):
                best = (site_loc, out, kwh)
        return best

    def _charge_reachable(self, loc: str, now: float) -> bool:
        if self.sites_by_loc.get(loc):
            return True
        return self._detour_candidate(loc, now) is not None

    def _chain_energy_to_site(self, ts: _TruckState, now: float) -> float:
        """Predicted battery kWh from the next task leg through successive
        legs until arriving at a location with a charger site on-site
        (or through all remaining tasks if none has one). Uses the leg
        energy table; predicted departure time is clamped to each task's
        earliest_start_min and then advanced by leg duration + service,
        so hour-dependent legs are priced at the hour they would
        actually run (a leg after a long wait must not be priced at the
        wait's start hour). Still a PREDICTION: charge/queue delays
        after `now` can shift actual departure hours."""
        total = 0.0
        t = now
        for task in ts.tasks[ts.next_task:]:
            t = max(t, task.earliest_start_min)
            leg = self.legs.lookup(task.origin, task.dest, t)
            kwh, _ = self.profiles.leg_energy(leg.profile, leg.distance_mi,
                                              "ev")
            total += kwh
            t += leg.duration_min + task.service_min
            if self.sites_by_loc.get(task.dest):
                break
        return total

    def _detour_drive(self, ts: _TruckState, now: float, dest: str,
                      event: str) -> None:
        leg = self.legs.lookup(ts.loc, dest, now)
        kwh, _ = self.profiles.leg_energy(leg.profile, leg.distance_mi, "ev")
        arrive = now + leg.duration_min
        ts.soc_kwh -= kwh
        ts.kwh_used += kwh
        ts.min_soc_frac = min(ts.min_soc_frac,
                              ts.soc_kwh / ts.truck.battery_kwh)
        ts.rows.append({
            "event": event, "task_id": "",
            "start_min": now, "end_min": arrive,
            "origin": ts.loc, "dest": dest,
            "distance_mi": leg.distance_mi, "profile": leg.profile,
            "energy_kwh": kwh, "fuel_gal": 0.0,
            "soc_frac_after": ts.soc_kwh / ts.truck.battery_kwh,
            "status": "",
        })
        ts.loc = dest
        self._push(arrive, "truck", ts.truck.id)

    def _smart_charge_want_kwh(self, ts: _TruckState, now: float,
                               extra_kwh: float = 0.0) -> float:
        """Charge ceiling: at least the 90% target, more (up to the pack)
        only when the predicted chain + reserve demands it."""
        truck = ts.truck
        reserve = self.cfg.smart_reserve_soc_frac * truck.battery_kwh
        chain = self._chain_energy_to_site(ts, now)
        want = max(self.cfg.target_soc_frac * truck.battery_kwh,
                   chain + extra_kwh + reserve)
        return min(want, truck.battery_kwh)

    def _maybe_opportunity_charge(self, ts: _TruckState, now: float,
                                  task: Task) -> None:
        """Task-gap / depot-dwell opportunity charging (rule a): SOC below
        the opportunity threshold, a plug free right now, an off-peak
        start, and only as much energy as fits before earliest_start."""
        truck = ts.truck
        if truck.powertrain == "ev":
            site = self._pick_site(ts.loc)
            thresh = self.cfg.smart_opportunity_soc_frac * truck.battery_kwh
            if (site is not None and ts.soc_kwh < thresh
                    and site.busy < site.site.n_plugs
                    and self._first_onpeak_overlap_end(now, now + 1e-6)
                    is None):
                batt_kw = min(site.site.kw_per_plug, PACK_LIMIT_KW)
                gap_kwh = charge_energy_in_min(
                    task.earliest_start_min - now, batt_kw,
                    truck.battery_kwh, self._soc_frac(ts))
                add = min(self.cfg.target_soc_frac * truck.battery_kwh
                          - ts.soc_kwh, gap_kwh)
                if add > 1e-9:
                    self._request_charge(ts, site, now, add)
                    return
        self._push(task.earliest_start_min, "truck", ts.truck.id)

    def _advance_smart(self, ts: _TruckState, now: float) -> None:
        truck = ts.truck
        if ts.detour_home is not None:
            if not ts.detour_charged:
                ts.detour_charged = True
                site = self._pick_site(ts.loc)
                if site is not None:
                    ret = self.legs.lookup(ts.loc, ts.detour_home, now)
                    ret_kwh, _ = self.profiles.leg_energy(
                        ret.profile, ret.distance_mi, "ev")
                    add = (self._smart_charge_want_kwh(ts, now,
                                                       extra_kwh=ret_kwh)
                           - ts.soc_kwh)
                    if add > 1e-9:
                        self._request_charge(ts, site, now, add)
                        return
            home = ts.detour_home
            ts.detour_home = None
            ts.detour_charged = False
            self._detour_drive(ts, now, home, "detour_return")
            return
        if ts.next_task >= len(ts.tasks):
            self._maybe_overnight_charge_smart(ts, now)
            return
        task = ts.tasks[ts.next_task]
        if now < task.earliest_start_min:
            self._maybe_opportunity_charge(ts, now, task)
            return
        leg = self.legs.lookup(task.origin, task.dest, now)
        if truck.powertrain == "ev":
            need_kwh, _ = self.profiles.leg_energy(leg.profile,
                                                   leg.distance_mi, "ev")
            reserve = self.cfg.smart_reserve_soc_frac * truck.battery_kwh
            chain_kwh = self._chain_energy_to_site(ts, now)
            if (ts.soc_kwh - chain_kwh < reserve
                    and ts.charge_tried_task != ts.next_task):
                ts.charge_tried_task = ts.next_task
                site = self._pick_site(ts.loc)
                if site is not None:
                    add = self._smart_charge_want_kwh(ts, now) - ts.soc_kwh
                    if add > 1e-9:
                        self._request_charge(ts, site, now, add)
                        return
                else:
                    det = self._detour_candidate(ts.loc, now)
                    if det is not None and ts.soc_kwh - det[2] >= 0.0:
                        ts.detour_home = ts.loc
                        ts.detour_charged = False
                        self._detour_drive(ts, now, det[0],
                                           "detour_to_charge")
                        return
            # charge stop already inserted (or none possible): dispatch
            # feasible legs, abort infeasible ones — same terminal
            # behavior as the naive policy.
            if ts.soc_kwh - need_kwh < 0.0:
                self._abort_low_soc(ts, now)
                return
        self._drive(ts, task, leg, now)

    def _maybe_overnight_charge_smart(self, ts: _TruckState,
                                      now: float) -> None:
        """Overnight top-up with TOU shifting (rule b): no next task, so
        slack is unbounded — start at the earliest time whose whole
        charge interval avoids the on-peak window."""
        truck = ts.truck
        if (truck.powertrain == "ev" and ts.loc == truck.depot
                and ts.phase != "overnight_done"):
            target = self.cfg.target_soc_frac * truck.battery_kwh
            add = target - ts.soc_kwh
            site = self._pick_site(ts.loc)
            if add > 1e-9 and site is not None:
                batt_kw = min(site.site.kw_per_plug, PACK_LIMIT_KW)
                # predicted duration of the charge this shift is about to
                # place: must use the same power model _start_charge will
                # bill it under, or the TOU shift lands on a stale length
                dur = charge_duration_min(add, batt_kw, truck.battery_kwh,
                                          self._soc_frac(ts))
                start = self._shift_charge_start(now, dur)
                if start > now:
                    self._push(start, "truck", truck.id)
                    return
                ts.phase = "overnight_done"
                self._request_charge(ts, site, now, add)
                return
        ts.done = True

    # ---- charger sites --------------------------------------------------
    @staticmethod
    def _soc_frac(ts: _TruckState) -> float:
        e = ts.truck.battery_kwh
        return (ts.soc_kwh / e) if e > 0.0 else 0.0

    def _pick_site(self, loc: str) -> Optional[_SiteState]:
        cands = self.sites_by_loc.get(loc, [])
        if not cands:
            return None
        # shortest effective queue, tie-broken by site_id (deterministic)
        return min(cands, key=lambda s: (max(0, s.busy + len(s.queue)
                                             - s.site.n_plugs),
                                         s.site.site_id))

    def _request_charge(self, ts: _TruckState, site: _SiteState,
                        now: float, add_kwh: float) -> None:
        ts.waiting = True
        if site.busy < site.site.n_plugs:
            self._start_charge(ts, site, now, add_kwh, waited=0.0)
        else:
            site.queue.append((ts.truck.id, add_kwh, now))

    def _start_charge(self, ts: _TruckState, site: _SiteState, now: float,
                      add_kwh: float, waited: float) -> None:
        site.busy += 1
        batt_kw = min(site.site.kw_per_plug, PACK_LIMIT_KW)
        taper = None
        if TAPER_ENABLED:
            batt_e = ts.truck.battery_kwh
            soc0 = self._soc_frac(ts)
            taper = (soc0, batt_kw, batt_e)
            dur_min = charge_duration_min(add_kwh, batt_kw, batt_e, soc0)
        else:
            dur_min = add_kwh / batt_kw * 60.0
        if taper is not None and dur_min > 0.0:
            # Still ONE billing interval per session (the cost report reads
            # len(intervals) as the session count), carrying the session
            # AVERAGE grid power so grid = battery / CHARGER_EFF stays
            # exact. Declared consequence: the instantaneous peak inside a
            # tapered session is smeared to its average, so
            # site_max_grid_kw - and hence the demand charge - is
            # UNDERSTATED when tapered sessions overlap.
            grid_kw = (add_kwh / CHARGER_EFF) / (dur_min / 60.0)
        else:
            grid_kw = batt_kw / CHARGER_EFF
        end = now + dur_min
        site.intervals.append((now, end, grid_kw))
        ts.queue_wait_min += waited
        self._push(end, "charge_done",
                   (ts.truck.id, site.site.site_id, now, add_kwh, grid_kw,
                    waited, taper))

    def _charge_done(self, now: float, truck_id: str, site_id: str,
                     started: float, add_kwh: float, grid_kw: float,
                     waited: float, taper=None) -> None:
        # taper is carried only for _finalize_horizon (partial credit of a
        # charge the horizon cuts short); a completed charge delivers
        # add_kwh whatever the power curve was.
        ts = self.trucks[truck_id]
        site = self.sites[site_id]
        ts.soc_kwh += add_kwh
        ts.kwh_charged += add_kwh
        ts.waiting = False
        ts.rows.append({
            "event": "charge", "task_id": "",
            "start_min": started, "end_min": now,
            "origin": site.site.location, "dest": site.site.location,
            "distance_mi": 0.0, "profile": site_id,
            "energy_kwh": add_kwh, "fuel_gal": 0.0,
            "soc_frac_after": ts.soc_kwh / ts.truck.battery_kwh,
            "status": ("waited_%.1f_min" % waited) if waited > 0 else "",
        })
        site.busy -= 1
        if site.queue:
            tid2, kwh2, enq_t = site.queue.popleft()
            ts2 = self.trucks[tid2]
            self._start_charge(ts2, site, now, kwh2, waited=now - enq_t)
        self._push(now, "truck", truck_id)

    # ---- results --------------------------------------------------------
    def site_max_grid_kw(self, site_id: str) -> float:
        """Peak concurrent grid draw at a site (step-function max)."""
        iv = self.sites[site_id].intervals
        if not iv:
            return 0.0
        events = []
        for a, b, kw in iv:
            events.append((a, kw))
            events.append((b, -kw))
        events.sort()
        cur = peak = 0.0
        for _, d in events:
            cur += d
            peak = max(peak, cur)
        return peak

    def energy_cost(self):
        """-> dict with TOU energy cost, per-period kWh, demand charge."""
        cfg = self.cfg
        usd = 0.0
        kwh_grid = 0.0
        by_period: Dict[str, float] = {}
        for sid in sorted(self.sites):
            for a, b, kw in self.sites[sid].intervals:
                c, per = self.tariff.interval_energy_cost(
                    cfg.season, cfg.day_type, a, b, kw)
                usd += c
                for k, v in per.items():
                    by_period[k] = by_period.get(k, 0.0) + v
                kwh_grid += kw * (b - a) / 60.0
        demand = sum(self.tariff.demand_charge(self.site_max_grid_kw(sid))
                     for sid in sorted(self.sites))
        return {"energy_usd_day": usd, "grid_kwh_day": kwh_grid,
                "kwh_by_period": by_period,
                "demand_usd_month": demand}

    def summary(self) -> dict:
        n_tasks = n_done = n_late = 0
        kwh = kwh_charged = gal = wait = 0.0
        max_wait = 0.0
        stranded = []
        returned = []
        horizon_incomplete = []
        min_soc = 1.0
        for tid in sorted(self.trucks):
            ts = self.trucks[tid]
            for row in ts.rows:
                if row["event"] == "drive" and row["task_id"]:
                    n_done += 1
                    if row["status"].startswith("late"):
                        n_late += 1
            n_tasks += len(ts.tasks)
            kwh += ts.kwh_used
            kwh_charged += ts.kwh_charged
            gal += ts.gal_used
            wait += ts.queue_wait_min
            max_wait = max(max_wait, ts.queue_wait_min)
            if ts.status == "stranded":
                stranded.append(tid)
            if ts.status == "returned_low_soc":
                returned.append(tid)
            if ts.status == "incomplete_at_horizon":
                horizon_incomplete.append(tid)
            if ts.truck.powertrain == "ev":
                min_soc = min(min_soc, ts.min_soc_frac)
        cost = self.energy_cost()
        n_ev = sum(1 for t in self.trucks.values()
                   if t.truck.powertrain == "ev")
        diesel_usd = gal * self.cfg.diesel_usd_per_gal
        return {
            "n_trucks": len(self.trucks), "n_ev": n_ev,
            "n_tasks": n_tasks, "n_completed": n_done, "n_late": n_late,
            "completion_rate": (n_done / n_tasks) if n_tasks else 1.0,
            "battery_kwh_driven": kwh, "battery_kwh_charged": kwh_charged,
            "diesel_gal": gal,
            "diesel_usd_day": diesel_usd,
            "diesel_price_usd_per_gal": self.cfg.diesel_usd_per_gal,
            "diesel_price_as_of": self.cfg.diesel_price_as_of,
            "diesel_price_status": self.cfg.diesel_price_status,
            "queue_wait_min_total": wait, "queue_wait_min_max_truck": max_wait,
            "stranded_trucks": stranded, "returned_low_soc_trucks": returned,
            "horizon_incomplete_trucks": horizon_incomplete,
            "fleet_min_soc_frac": min_soc if n_ev else "",
            **cost,
        }

    def timeline_rows(self) -> List[dict]:
        out = []
        for tid in sorted(self.trucks):
            ts = self.trucks[tid]
            for row in sorted(ts.rows, key=lambda r: (r["start_min"],
                                                      r["end_min"])):
                r = dict(row)
                r["truck_id"] = tid
                r["powertrain"] = ts.truck.powertrain
                r["start"] = fmt_hhmm(r.pop("start_min"))
                r["end"] = fmt_hhmm(r.pop("end_min"))
                out.append(r)
        return out
