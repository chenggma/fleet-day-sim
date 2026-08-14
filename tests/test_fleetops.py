"""Tests for the fleetops discrete-event fleet-day simulator."""

import csv
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from fleetops import (  # noqa: E402
    ChargerSite, FleetDaySim, Leg, LegTable, SimConfig, Tariff, Task, Truck,
)
from fleetops.engine import CHARGER_EFF  # noqa: E402
from fleetops.profiles import ProfileLibrary  # noqa: E402
from fleetops.report import timeline_csv_bytes  # noqa: E402
from fleetops import make_representative, run_day  # noqa: E402
from fleetops import sweep_electrification, sweep_sites  # noqa: E402


def _test_tariff(demand_per_kw=0.0):
    """Simple 24h tariff: off-peak $0.10 except on-peak 16-21 at $0.50."""
    win = lambda a, b, name, v: {  # noqa: E731
        "name": name, "start": a, "end": b,
        "energy_usd_per_kwh": {"value": v, "status": "TEST"}}
    day = [win("00:00", "16:00", "off_peak", 0.10),
           win("16:00", "21:00", "on_peak", 0.50),
           win("21:00", "24:00", "off_peak", 0.10)]
    return Tariff({
        "name": "test tariff",
        "customer_charge_usd_month": {"value": 0.0, "status": "TEST"},
        "demand_usd_per_kw_month": {"value": demand_per_kw, "status": "TEST"},
        "windows": {"summer": {"months": [6], "weekday": day}}})


class SyntheticScenario:
    """Tiny controllable scenario on a constant-speed synthetic profile."""

    def __init__(self, n_trucks=3, n_plugs=1, distance_mi=10.0):
        self.tmp = tempfile.mkdtemp(prefix="fleetops_test_")
        with open(os.path.join(self.tmp, "const10.csv"), "w") as fh:
            fh.write("seconds,speed_mps\n")
            for s in range(120):
                fh.write("%d,10.0\n" % s)
        self.lib = ProfileLibrary(cycle_dir=self.tmp)
        need, _ = self.lib.leg_energy("const10", distance_mi, "ev")
        self.need = need
        self.batt = need * 1.1
        self.trucks = [
            Truck(id="T%d" % (i + 1), powertrain="ev",
                  battery_kwh=self.batt, depot="A")
            for i in range(n_trucks)]
        self.tasks = {
            t.id: [Task(task_id=t.id + "-1", origin="A", dest="B",
                        earliest_start_min=8 * 60.0,
                        latest_end_min=12 * 60.0, service_min=0.0)]
            for t in self.trucks}
        self.legs = LegTable([
            Leg("A", "B", "*", distance_mi, 60.0, "const10"),
            Leg("B", "A", "*", distance_mi, 60.0, "const10")])
        self.sites = [ChargerSite("S1", "A", n_plugs, 100.0)]

    def sim(self, tariff=None, sites=None, config=None):
        s = FleetDaySim(self.trucks, self.tasks, self.legs,
                        self.sites if sites is None else sites,
                        tariff or _test_tariff(), profiles=self.lib,
                        config=config or SimConfig())
        s.run()
        return s

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestTariffMath(unittest.TestCase):
    def test_interval_cost_hand_computed(self):
        # Hand-computed example: constant 100 kW grid draw from 15:00 to
        # 17:00 on a summer weekday under the test tariff:
        #   15:00-16:00 = 100 kWh at $0.10 = $10.00
        #   16:00-17:00 = 100 kWh at $0.50 = $50.00  -> total $60.00
        t = _test_tariff()
        usd, per = t.interval_energy_cost("summer", "weekday",
                                          15 * 60.0, 17 * 60.0, 100.0)
        self.assertAlmostEqual(usd, 60.0, places=9)
        self.assertAlmostEqual(per["off_peak"], 100.0, places=9)
        self.assertAlmostEqual(per["on_peak"], 100.0, places=9)

    def test_interval_cost_wraps_midnight(self):
        # 23:00 -> 01:00 next day: 2 h off-peak at 50 kW = 100 kWh -> $10
        t = _test_tariff()
        usd, per = t.interval_energy_cost("summer", "weekday",
                                          23 * 60.0, 25 * 60.0, 50.0)
        self.assertAlmostEqual(usd, 10.0, places=9)
        self.assertAlmostEqual(per["off_peak"], 100.0, places=9)

    def test_demand_charge_hand_computed(self):
        # 80 kW site peak at $12.50/kW-month -> $1000.00/month
        t = _test_tariff(demand_per_kw=12.5)
        self.assertAlmostEqual(t.demand_charge(80.0), 1000.0, places=9)

    def test_windows_must_tile_24h(self):
        with self.assertRaises(ValueError):
            Tariff({"name": "bad",
                    "customer_charge_usd_month": {"value": 0, "status": ""},
                    "demand_usd_per_kw_month": {"value": 0, "status": ""},
                    "windows": {"summer": {"months": [6], "weekday": [
                        {"name": "x", "start": "00:00", "end": "12:00",
                         "energy_usd_per_kwh": {"value": 0.1,
                                                "status": ""}}]}}})

    def test_shipped_sce_tariff_is_real_transcribed(self):
        # 2026-07-25: rate values transcribed from the CPUC-filed
        # ELECTRIC_SCHEDULES_TOU-EV-9.pdf (Sheet 91208-E, eff 2026-06-01,
        # below-2kV bundled) - no placeholders may remain, and the
        # provenance label must be surfaced for output headers.
        path = os.path.join(REPO, "fleetops", "data",
                            "tariff_sce_tou_ev_9.json")
        t = Tariff.from_json(path)
        self.assertEqual(t.placeholder_notes(), [])
        self.assertTrue(t.status_label().startswith("REAL-TRANSCRIBED"),
                        t.status_label())
        self.assertEqual(t.as_of, "2026-06-01")
        # structure: summer weekday on-peak is 16:00-21:00 per PDF p.5
        w = t.period_at("summer", "weekday", 17 * 60.0)
        self.assertEqual(w["name"], "on_peak")
        # hand-recomputed from PDF p.2 (below 2 kV, bundled):
        #   delivery Total 0.28161 + generation UG 0.27247
        #   + FRC 0.00365 + MCAM 0.00146 = 0.55919 $/kWh
        self.assertAlmostEqual(float(w["rate"]["value"]), 0.55919, places=9)
        w = t.period_at("winter", "weekday", 10 * 60.0)
        self.assertEqual(w["name"], "super_off_peak")
        # hand-recomputed: 0.07877 + 0.03813 + 0.00365 + 0.00146 = 0.12201
        self.assertAlmostEqual(float(w["rate"]["value"]), 0.12201, places=9)
        # demand charge is genuinely $0.00 (PDF p.1: none since 2019-03-01)
        self.assertEqual(float(t.demand["value"]), 0.0)
        self.assertIn("REAL-TRANSCRIBED", t.demand["status"])

    def test_shipped_sce_tariff_hand_computed_interval(self):
        # Hand-computed on the SHIPPED tariff (summer weekday, PDF p.2):
        #   15:00-16:00 = 100 kWh at $0.20427/kWh = $20.427
        #   16:00-17:00 = 100 kWh at $0.55919/kWh = $55.919
        #   total 15:00-17:00 at constant 100 kW    = $76.346
        path = os.path.join(REPO, "fleetops", "data",
                            "tariff_sce_tou_ev_9.json")
        t = Tariff.from_json(path)
        usd, per = t.interval_energy_cost("summer", "weekday",
                                          15 * 60.0, 17 * 60.0, 100.0)
        self.assertAlmostEqual(usd, 76.346, places=9)
        self.assertAlmostEqual(per["off_peak"], 100.0, places=9)
        self.assertAlmostEqual(per["on_peak"], 100.0, places=9)


class TestEngineCore(unittest.TestCase):
    def setUp(self):
        self.sc = SyntheticScenario()

    def tearDown(self):
        self.sc.cleanup()

    def test_energy_conservation(self):
        sim = self.sc.sim()
        for tid, ts in sim.trucks.items():
            start = ts.truck.battery_kwh * sim.cfg.target_soc_frac
            drive_kwh = sum(r["energy_kwh"] for r in ts.rows
                            if r["event"] in ("drive", "deadhead_to_depot"))
            charge_kwh = sum(r["energy_kwh"] for r in ts.rows
                             if r["event"] == "charge")
            self.assertAlmostEqual(drive_kwh, ts.kwh_used, places=9)
            self.assertAlmostEqual(charge_kwh, ts.kwh_charged, places=9)
            self.assertAlmostEqual(start + charge_kwh - drive_kwh,
                                   ts.soc_kwh, places=9)
        # grid energy = battery energy / efficiency
        s = sim.summary()
        self.assertAlmostEqual(s["grid_kwh_day"],
                               s["battery_kwh_charged"] / CHARGER_EFF,
                               places=6)

    def test_queue_never_exceeds_plugs_and_fifo(self):
        sim = self.sc.sim()
        site = sim.sites["S1"]
        # all three trucks had to charge before departing
        charge_rows = [(r["start_min"], r["end_min"], tid)
                       for tid, ts in sim.trucks.items()
                       for r in ts.rows if r["event"] == "charge"]
        self.assertGreaterEqual(len(charge_rows), 3)
        # plug-capacity invariant via the step-function peak
        max_kw = sim.site_max_grid_kw("S1")
        per_plug_grid = min(100.0, 350.0) / CHARGER_EFF
        self.assertLessEqual(max_kw, per_plug_grid * site.site.n_plugs + 1e-9)
        # FIFO: charge start order == request order == truck id order here
        first_charges = sorted([r for r in charge_rows], key=lambda r: r[0])
        self.assertEqual([r[2] for r in first_charges[:3]],
                         ["T1", "T2", "T3"])
        # non-overlap on a single plug
        ordered = sorted(site.intervals)
        for (a1, b1, _), (a2, b2, _) in zip(ordered, ordered[1:]):
            self.assertLessEqual(b1, a2 + 1e-9)

    def test_completion_late_iff_arrival_after_latest_end(self):
        # duration 60 min from 08:00 -> arrival 09:00
        for latest, expect in ((9 * 60.0, "on_time"),      # arrival == latest
                               (9 * 60.0 - 1, "late"),
                               (9 * 60.0 + 1, "on_time")):
            sc = SyntheticScenario(n_trucks=1, n_plugs=1)
            try:
                # big battery so no pre-departure charge shifts the timing
                sc.trucks = [Truck(id="T1", powertrain="ev",
                                   battery_kwh=sc.need * 10.0, depot="A")]
                sc.tasks["T1"] = [Task("T1-1", "A", "B", 8 * 60.0, latest,
                                       0.0)]
                sim = sc.sim()
                rows = [r for r in sim.trucks["T1"].rows
                        if r["event"] == "drive"]
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["status"], expect,
                                 "latest_end=%s" % latest)
            finally:
                sc.cleanup()

    def test_stranded_when_infeasible_and_no_charger(self):
        sc = SyntheticScenario(n_trucks=1)
        try:
            # no chargers anywhere and a leg longer than the battery allows
            sc.tasks["T1"] = [
                Task("T1-1", "A", "B", 8 * 60.0, 20 * 60.0, 0.0),
                Task("T1-2", "B", "A", 8 * 60.0, 20 * 60.0, 0.0),
                Task("T1-3", "A", "B", 8 * 60.0, 20 * 60.0, 0.0)]
            sim = sc.sim(sites=[])
            s = sim.summary()
            self.assertLess(s["completion_rate"], 1.0)
            ts = sim.trucks["T1"]
            self.assertIn(ts.status, ("stranded", "returned_low_soc"))
            not_run = [r for r in ts.rows if r["event"] == "task_not_run"]
            self.assertGreater(len(not_run), 0)
        finally:
            sc.cleanup()


class TestHorizonTruncation(unittest.TestCase):
    """A charge that cannot finish before max_time_min must be billed
    only up to the horizon, credit pro-rata SOC, and flag the truck."""

    def test_charge_cut_by_horizon_is_truncated_and_flagged(self):
        sc = SyntheticScenario(n_trucks=1)
        try:
            # 0.005 kW plug: the pre-departure charge cannot finish
            # inside the 48 h horizon
            slow = [ChargerSite("S1", "A", 1, 0.005)]
            sim = sc.sim(sites=slow)
            horizon = sim.cfg.max_time_min
            ts = sim.trucks["T1"]
            # billed intervals never extend past the horizon
            for a, b, _kw in sim.sites["S1"].intervals:
                self.assertLessEqual(b, horizon + 1e-9)
            # grid = battery / CHARGER_EFF invariant survives truncation
            s = sim.summary()
            self.assertAlmostEqual(s["grid_kwh_day"],
                                   s["battery_kwh_charged"] / CHARGER_EFF,
                                   places=6)
            self.assertGreater(s["battery_kwh_charged"], 0.0)
            # truck is loudly flagged, not silently "ok"/waiting
            self.assertEqual(ts.status, "incomplete_at_horizon")
            self.assertFalse(ts.waiting)
            self.assertTrue(ts.done)
            self.assertEqual(s["horizon_incomplete_trucks"], ["T1"])
            events = [r["event"] for r in ts.rows]
            self.assertIn("charge_truncated_at_horizon", events)
            self.assertIn("task_not_run", events)
            trunc = [r for r in ts.rows
                     if r["event"] == "charge_truncated_at_horizon"][0]
            self.assertEqual(trunc["status"], "sim_horizon_reached")
            self.assertAlmostEqual(trunc["energy_kwh"], ts.kwh_charged,
                                   places=9)
        finally:
            sc.cleanup()


class TestBelowReserveMarker(unittest.TestCase):
    def test_drive_row_flags_landing_below_reserve(self):
        sc = SyntheticScenario(n_trucks=1)
        try:
            # feasible leg, no charger anywhere: lands below 15% reserve
            sc.trucks = [Truck(id="T1", powertrain="ev",
                               battery_kwh=sc.need * 1.2, depot="A")]
            sim = sc.sim(sites=[])
            rows = [r for r in sim.trucks["T1"].rows
                    if r["event"] == "drive"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["status"], "on_time_below_reserve")
            self.assertLess(rows[0]["soc_frac_after"],
                            sim.cfg.reserve_soc_frac)
            # lateness accounting still counts suffixed "late_*" rows
            self.assertEqual(sim.summary()["n_late"], 0)
        finally:
            sc.cleanup()


class TestDeterminism(unittest.TestCase):
    def test_same_seed_byte_identical_scenario_and_run(self):
        d1 = tempfile.mkdtemp(prefix="fleetops_det1_")
        d2 = tempfile.mkdtemp(prefix="fleetops_det2_")
        try:
            make_representative.main(seed=7, outdir=d1)
            make_representative.main(seed=7, outdir=d2)
            for name in sorted(os.listdir(d1)):
                with open(os.path.join(d1, name), "rb") as f1, \
                        open(os.path.join(d2, name), "rb") as f2:
                    self.assertEqual(f1.read(), f2.read(), name)
            outs = []
            for d in (d1, d2):
                fleet, schedule, legs, sites, tariff = run_day.load_scenario(
                    "depot_only", scen_dir=d)
                fleet = run_day.electrify(fleet, 6)
                sim = run_day.run_day(fleet, schedule, legs, sites, tariff)
                outs.append((timeline_csv_bytes(sim.timeline_rows()),
                             json.dumps(sim.summary(), sort_keys=True)))
            self.assertEqual(outs[0][0], outs[1][0])
            self.assertEqual(outs[0][1], outs[1][1])
        finally:
            shutil.rmtree(d1, ignore_errors=True)
            shutil.rmtree(d2, ignore_errors=True)

    def test_different_seed_differs(self):
        d1 = tempfile.mkdtemp(prefix="fleetops_det3_")
        d2 = tempfile.mkdtemp(prefix="fleetops_det4_")
        try:
            make_representative.main(seed=1, outdir=d1)
            make_representative.main(seed=2, outdir=d2)
            with open(os.path.join(d1, "schedule.json"), "rb") as f1, \
                    open(os.path.join(d2, "schedule.json"), "rb") as f2:
                self.assertNotEqual(f1.read(), f2.read())
        finally:
            shutil.rmtree(d1, ignore_errors=True)
            shutil.rmtree(d2, ignore_errors=True)


class TestSweepsSmoke(unittest.TestCase):
    def test_sweep_electrification_smoke(self):
        out = tempfile.mkdtemp(prefix="fleetops_sweepE_")
        try:
            rows, csv_path, svg_path, caveats = sweep_electrification.sweep(
                chargers="depot_only", step_pct=50, outdir=out)
            self.assertEqual([r["pct_electrified"] for r in rows],
                             [0, 50, 100])
            self.assertTrue(os.path.exists(csv_path))
            self.assertTrue(os.path.exists(svg_path))
            with open(csv_path) as fh:
                first = fh.readline()
                # honesty label embedded in the CSV itself
                self.assertTrue(first.startswith("# REPRESENTATIVE"), first)
                self.assertIn("UNCALIBRATED", first)
                got = list(csv.DictReader(fh))
            self.assertEqual(len(got), 3)
            self.assertEqual(got[0]["completion_rate"], "1.0")
            with open(svg_path) as fh:
                svg = fh.read()
            self.assertIn("<svg", svg)
            self.assertIn("Task completion", svg)
            # provenance labels must follow the dollars into the caveats
            self.assertTrue(any("REAL-TRANSCRIBED" in c for c in caveats),
                            caveats)
            self.assertTrue(any("REAL-EIA" in c or "ASSUMED price" in c
                                for c in caveats), caveats)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_sweep_sites_smoke(self):
        out = tempfile.mkdtemp(prefix="fleetops_sweepS_")
        try:
            rows, csv_path, caveats = sweep_sites.sweep(n_ev=20, outdir=out)
            self.assertTrue(os.path.exists(csv_path))
            with open(csv_path) as fh:
                self.assertTrue(fh.readline().startswith("# REPRESENTATIVE"))
            self.assertEqual(rows[0]["scenario"], "baseline_depot_only")
            self.assertGreater(len(rows), 1)
            # candidate sites are real AFDC stations
            for r in rows[1:]:
                self.assertTrue(r["site_id"].startswith("AFDC_"))
            # deltas are relative to baseline
            self.assertEqual(rows[0]["delta_cost_usd_day"], 0.0)
        finally:
            shutil.rmtree(out, ignore_errors=True)


class TestChargePolicies(unittest.TestCase):
    """smart_baseline must bracket the naive policy on the shipped
    REPRESENTATIVE depot-only 20-EV day: completion >=, on-peak share <,
    strict reserve honored, and stay byte-deterministic."""

    @classmethod
    def setUpClass(cls):
        cls.profiles = ProfileLibrary()
        fleet0, schedule, legs, sites, tariff = run_day.load_scenario(
            "depot_only")
        fleet = run_day.electrify(fleet0, 20)
        cls.sims = {}
        for policy in ("naive_greedy", "smart_baseline"):
            cls.sims[policy] = run_day.run_day(
                fleet, schedule, legs, sites, tariff, cls.profiles,
                SimConfig(charge_policy=policy))

    def test_policy_alias_and_validation(self):
        sc = SyntheticScenario(n_trucks=1)
        try:
            s = FleetDaySim(sc.trucks, sc.tasks, sc.legs, sc.sites,
                            _test_tariff(), profiles=sc.lib,
                            config=SimConfig(charge_policy="greedy"))
            self.assertEqual(s._policy, "naive_greedy")
            with self.assertRaises(ValueError):
                FleetDaySim(sc.trucks, sc.tasks, sc.legs, sc.sites,
                            _test_tariff(), profiles=sc.lib,
                            config=SimConfig(charge_policy="clever"))
        finally:
            sc.cleanup()

    def test_smart_same_seed_byte_identical(self):
        d1 = tempfile.mkdtemp(prefix="fleetops_smart_det1_")
        d2 = tempfile.mkdtemp(prefix="fleetops_smart_det2_")
        try:
            outs = []
            for d in (d1, d2):
                make_representative.main(seed=7, outdir=d)
                fleet, schedule, legs, sites, tariff = \
                    run_day.load_scenario("depot_only", scen_dir=d)
                fleet = run_day.electrify(fleet, 20)
                sim = run_day.run_day(
                    fleet, schedule, legs, sites, tariff, self.profiles,
                    SimConfig(charge_policy="smart_baseline"))
                outs.append((timeline_csv_bytes(sim.timeline_rows()),
                             json.dumps(sim.summary(), sort_keys=True)))
            self.assertEqual(outs[0][0], outs[1][0])
            self.assertEqual(outs[0][1], outs[1][1])
        finally:
            shutil.rmtree(d1, ignore_errors=True)
            shutil.rmtree(d2, ignore_errors=True)

    def test_smart_completion_ge_naive(self):
        s_naive = self.sims["naive_greedy"].summary()
        s_smart = self.sims["smart_baseline"].summary()
        self.assertGreaterEqual(s_smart["completion_rate"],
                                s_naive["completion_rate"])
        # and the smart policy actually eliminates strand-or-abort here
        self.assertEqual(s_smart["stranded_trucks"], [])
        self.assertEqual(s_smart["returned_low_soc_trucks"], [])

    def test_smart_onpeak_share_lt_naive(self):
        def share(s):
            return (s["kwh_by_period"].get("on_peak", 0.0)
                    / s["grid_kwh_day"])
        self.assertLess(share(self.sims["smart_baseline"].summary()),
                        share(self.sims["naive_greedy"].summary()))

    def test_smart_reserve_never_violated(self):
        # no drive row may end below the strict reserve without a charge
        # event (an inserted charge stop) earlier in the truck's day
        sim = self.sims["smart_baseline"]
        res = sim.cfg.smart_reserve_soc_frac
        for tid in sorted(sim.trucks):
            ts = sim.trucks[tid]
            charged = False
            for row in sorted(ts.rows, key=lambda r: (r["start_min"],
                                                      r["end_min"])):
                if row["event"] in ("charge",
                                    "charge_truncated_at_horizon"):
                    charged = True
                if row["event"] == "drive" and row["soc_frac_after"] != "":
                    if row["soc_frac_after"] < res - 1e-9:
                        self.assertTrue(
                            charged,
                            "%s drove below reserve with no prior charge "
                            "stop: %r" % (tid, row))
        # pin the shipped day's zero-margin property explicitly: on the
        # REPRESENTATIVE depot-only 20-EV day the smart policy holds the
        # fleet-wide minimum SOC at (not below) the 20% strict reserve.
        # The guard above never fires on this day (no below-reserve
        # drive rows exist), so this assertion is what actually binds.
        s = sim.summary()
        self.assertGreaterEqual(s["fleet_min_soc_frac"], res - 1e-9)

    def test_chain_lookahead_prices_legs_at_earliest_start_hour(self):
        # Regression for the strict-reserve lookahead: a leg that cannot
        # depart before its task's earliest_start must be priced at that
        # hour, not at (previous arrival + service). Here the B->C leg
        # has a cheap 1-mile hour-9 variant and a 30-mile "*" fallback;
        # the task's earliest_start is 14:00, so the chain prediction
        # must use the 30-mile variant. Before the fix the predicted
        # time reached B at hour 9 and priced the cheap variant,
        # defeating the reserve guarantee on hour-dependent leg tables.
        sc = SyntheticScenario(n_trucks=1)
        try:
            lib = sc.lib
            need10, _ = lib.leg_energy("const10", 10.0, "ev")
            need30, _ = lib.leg_energy("const10", 30.0, "ev")
            trucks = [Truck(id="T1", powertrain="ev",
                            battery_kwh=need30 * 4.0, depot="A")]
            tasks = {"T1": [
                Task("T1-1", "A", "B", 8 * 60.0, 20 * 60.0, 0.0),
                Task("T1-2", "B", "C", 14 * 60.0, 23 * 60.0, 0.0)]}
            legs = LegTable([
                Leg("A", "B", "*", 10.0, 60.0, "const10"),
                Leg("B", "C", 9, 1.0, 10.0, "const10"),
                Leg("B", "C", "*", 30.0, 90.0, "const10")])
            sites = [ChargerSite("S1", "C", 1, 100.0)]
            sim = FleetDaySim(trucks, tasks, legs, sites, _test_tariff(),
                              profiles=lib,
                              config=SimConfig(
                                  charge_policy="smart_baseline"))
            chain = sim._chain_energy_to_site(sim.trucks["T1"], 8 * 60.0)
            self.assertAlmostEqual(chain, need10 + need30, places=9)
        finally:
            sc.cleanup()

    def test_smart_inserts_charge_stop_immediately_before_reserve_dip(self):
        # Force a below-reserve situation that even a full pack cannot
        # avoid: one 10-mile leg needing 85% of the pack, charger at the
        # origin only. The smart policy must insert the charge stop as
        # the row immediately before the offending leg, and the drive
        # row must carry the _below_reserve suffix. (The shipped
        # REPRESENTATIVE day has no below-reserve smart rows, so this
        # synthetic day is what exercises the mechanism.)
        sc = SyntheticScenario(n_trucks=1)
        try:
            lib = sc.lib
            need10, _ = lib.leg_energy("const10", 10.0, "ev")
            batt = need10 / 0.85
            trucks = [Truck(id="T1", powertrain="ev",
                            battery_kwh=batt, depot="A")]
            tasks = {"T1": [Task("T1-1", "A", "B", 8 * 60.0, 20 * 60.0,
                                 0.0)]}
            legs = LegTable([Leg("A", "B", "*", 10.0, 60.0, "const10")])
            sites = [ChargerSite("S1", "A", 1, 100.0)]
            sim = FleetDaySim(trucks, tasks, legs, sites, _test_tariff(),
                              profiles=lib,
                              config=SimConfig(
                                  charge_policy="smart_baseline"))
            sim.run()
            rows = sorted(sim.trucks["T1"].rows,
                          key=lambda r: (r["start_min"], r["end_min"]))
            below = [i for i, r in enumerate(rows)
                     if r["event"] == "drive"
                     and r["status"].endswith("_below_reserve")]
            self.assertEqual(len(below), 1)
            i = below[0]
            self.assertLess(rows[i]["soc_frac_after"],
                            sim.cfg.smart_reserve_soc_frac)
            # the inserted charge stop is the immediately preceding row
            self.assertGreater(i, 0)
            self.assertEqual(rows[i - 1]["event"], "charge")
            self.assertLessEqual(rows[i - 1]["end_min"],
                                 rows[i]["start_min"] + 1e-9)
            # and the charge filled the pack (full pack still cannot
            # keep the leg above reserve -- that is the point)
            self.assertAlmostEqual(rows[i - 1]["soc_frac_after"], 1.0,
                                   places=9)
        finally:
            sc.cleanup()

    def test_smart_uses_detours_and_conserves_energy(self):
        sim = self.sims["smart_baseline"]
        drive_events = ("drive", "deadhead_to_depot", "detour_to_charge",
                        "detour_return")
        n_detour = 0
        for tid, ts in sim.trucks.items():
            start = ts.truck.battery_kwh * sim.cfg.target_soc_frac
            drive_kwh = sum(r["energy_kwh"] for r in ts.rows
                            if r["event"] in drive_events)
            charge_kwh = sum(r["energy_kwh"] for r in ts.rows
                             if r["event"] in
                             ("charge", "charge_truncated_at_horizon"))
            n_detour += sum(1 for r in ts.rows
                            if r["event"] == "detour_to_charge")
            self.assertAlmostEqual(drive_kwh, ts.kwh_used, places=6)
            self.assertAlmostEqual(charge_kwh, ts.kwh_charged, places=6)
            self.assertAlmostEqual(start + charge_kwh - drive_kwh,
                                   ts.soc_kwh, places=6)
        # depot-only forces detour charging; naive never detours
        self.assertGreater(n_detour, 0)
        for ts in self.sims["naive_greedy"].trucks.values():
            for r in ts.rows:
                self.assertNotIn(r["event"],
                                 ("detour_to_charge", "detour_return"))
        s = sim.summary()
        self.assertAlmostEqual(s["grid_kwh_day"],
                               s["battery_kwh_charged"] / CHARGER_EFF,
                               places=6)

    def test_smart_overnight_charge_shifted_off_peak(self):
        # truck ends its day at the depot at 17:30 (on-peak): naive
        # charges immediately in the 16:00-21:00 window, smart shifts
        # the whole overnight charge past 21:00
        for policy, expect_on_peak in (("naive_greedy", True),
                                       ("smart_baseline", False)):
            sc = SyntheticScenario(n_trucks=1, n_plugs=1)
            try:
                batt = sc.need * 4.0
                sc.trucks = [Truck(id="T1", powertrain="ev",
                                   battery_kwh=batt, depot="A")]
                sc.tasks["T1"] = [
                    Task("T1-1", "A", "B", 8 * 60.0, 20 * 60.0, 0.0),
                    Task("T1-2", "B", "A", 16.5 * 60.0, 23 * 60.0, 0.0)]
                sim = sc.sim(config=SimConfig(charge_policy=policy))
                iv = sim.sites["S1"].intervals
                self.assertTrue(iv)
                on_peak = any(a < 21 * 60.0 and 16 * 60.0 < b
                              for a, b, _kw in iv)
                self.assertEqual(on_peak, expect_on_peak, policy)
                # both policies still top the truck back up
                self.assertGreater(sim.trucks["T1"].kwh_charged, 0.0)
            finally:
                sc.cleanup()

    def test_smart_opportunity_charge_in_task_gap(self):
        # gap at B from 09:00 to 14:00 with a free plug: smart tops up
        # during the gap without delaying the 14:00 departure; naive
        # does not charge at B at all
        for policy, expect_charge_at_b in (("naive_greedy", False),
                                           ("smart_baseline", True)):
            sc = SyntheticScenario(n_trucks=1, n_plugs=1)
            try:
                batt = sc.need * 4.0
                sc.trucks = [Truck(id="T1", powertrain="ev",
                                   battery_kwh=batt, depot="A")]
                sc.tasks["T1"] = [
                    Task("T1-1", "A", "B", 8 * 60.0, 20 * 60.0, 0.0),
                    Task("T1-2", "B", "A", 14 * 60.0, 23 * 60.0, 0.0)]
                sites = sc.sites + [ChargerSite("S2", "B", 1, 100.0)]
                sim = sc.sim(sites=sites,
                             config=SimConfig(charge_policy=policy))
                ts = sim.trucks["T1"]
                b_charges = [r for r in ts.rows if r["event"] == "charge"
                             and r["origin"] == "B"]
                self.assertEqual(bool(b_charges), expect_charge_at_b,
                                 policy)
                departs = [r["start_min"] for r in ts.rows
                           if r["event"] == "drive"
                           and r["task_id"] == "T1-2"]
                self.assertEqual(departs, [14 * 60.0], policy)
                if b_charges:
                    # opportunity charge fits inside the gap
                    self.assertGreaterEqual(b_charges[0]["start_min"],
                                            9 * 60.0)
                    self.assertLessEqual(b_charges[0]["end_min"],
                                         14 * 60.0 + 1e-9)
            finally:
                sc.cleanup()


class TestProfiles(unittest.TestCase):
    def test_leg_distance_matches_target(self):
        lib = ProfileLibrary()
        for prof in ("drayage_composite", "baltimore_parcel_delivery",
                     "hhddt_cruise"):
            for dist in (15.0, 21.24, 45.0):
                _, actual = lib.leg_energy(prof, dist, "ev")
                # tiling truncates within one second of travel of the target
                self.assertGreaterEqual(actual, dist)
                self.assertLess(actual - dist, 0.05)

    def test_diesel_and_ev_energy_positive(self):
        lib = ProfileLibrary()
        kwh, _ = lib.leg_energy("drayage_composite", 20.0, "ev")
        gal, _ = lib.leg_energy("drayage_composite", 20.0, "diesel")
        self.assertGreater(kwh, 0.0)
        self.assertGreater(gal, 0.0)


class TestDieselPriceProvenance(unittest.TestCase):
    def test_shipped_eia_price_loaded_into_config(self):
        # data/diesel_price_ca_eia.json is the source of truth; the
        # config must carry {value, as_of, source, status REAL-EIA}
        with open(run_day.DIESEL_JSON) as fh:
            doc = json.load(fh)
        cfg = run_day.default_sim_config()
        self.assertEqual(cfg.diesel_usd_per_gal, doc["usd_per_gal"])
        self.assertEqual(cfg.diesel_price_as_of, doc["as_of"])
        self.assertEqual(cfg.diesel_price_status, "REAL-EIA")
        self.assertIn("eia.gov", cfg.diesel_price_source)
        lbl = run_day.diesel_price_label(cfg)
        self.assertIn("REAL-EIA", lbl)
        self.assertIn("week of %s" % doc["as_of"], lbl)

    def test_missing_file_falls_back_to_assumed_5(self):
        # documented fallback: no EIA file -> old ASSUMED $5.00/gal
        self.assertEqual(run_day.load_diesel_price("/nonexistent.json"), {})
        cfg = SimConfig()
        self.assertEqual(cfg.diesel_usd_per_gal, 5.00)
        self.assertTrue(cfg.diesel_price_status.startswith("ASSUMED"))
        self.assertIn("ASSUMED", run_day.diesel_price_label(cfg))

    def test_summary_line_prints_eia_provenance(self):
        from fleetops.report import fleet_summary_lines
        sc = SyntheticScenario()
        try:
            cfg = run_day.default_sim_config()
            sim = sc.sim(config=cfg)
            lines = fleet_summary_lines(sim.summary(), _test_tariff(), cfg)
            diesel_lines = [ln for ln in lines if ln.startswith("diesel")]
            self.assertEqual(len(diesel_lines), 1)
            self.assertIn("EIA CA on-highway, week of %s"
                          % cfg.diesel_price_as_of, diesel_lines[0])
            self.assertIn("$%.2f/gal" % cfg.diesel_usd_per_gal,
                          diesel_lines[0])
        finally:
            sc.cleanup()


if __name__ == "__main__":
    unittest.main()
