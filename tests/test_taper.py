"""Tests for the optional CC-CV charge taper (fleetops.engine).

Two jobs: (1) lock the DEFAULT-OFF path to the legacy constant-power
arithmetic bit-for-bit, so no shipped number moves; (2) check the
closed-form taper integral against a fine numerical integration and pin
the one-signed direction (occupancy per kWh only goes up).
"""

import math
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
from fleetops import engine  # noqa: E402
from fleetops.engine import (  # noqa: E402
    CHARGER_EFF, charge_duration_min, charge_energy_in_min, taper_power_frac,
)
from fleetops.profiles import ProfileLibrary  # noqa: E402

KNEE = 0.80
END = 0.35


def _tariff():
    win = lambda a, b, name, v: {  # noqa: E731
        "name": name, "start": a, "end": b,
        "energy_usd_per_kwh": {"value": v, "status": "TEST"}}
    day = [win("00:00", "16:00", "off_peak", 0.10),
           win("16:00", "21:00", "on_peak", 0.50),
           win("21:00", "24:00", "off_peak", 0.10)]
    return Tariff({
        "name": "test tariff",
        "customer_charge_usd_month": {"value": 0.0, "status": "TEST"},
        "demand_usd_per_kw_month": {"value": 0.0, "status": "TEST"},
        "windows": {"summer": {"months": [6], "weekday": day}}})


class _Scenario:
    """One EV, A->B->A on a constant-speed synthetic profile.

    battery_mult sets battery_kwh = battery_mult * (one leg's energy),
    which is how the charged SOC window is placed relative to the knee:
    3.0 -> the overnight top-up crosses the knee from well below it;
    1.1 -> the pre-departure charge sits entirely above it.
    """

    def __init__(self, battery_mult=3.0, plug_kw=100.0, n_plugs=1):
        self.tmp = tempfile.mkdtemp(prefix="fleetops_taper_")
        with open(os.path.join(self.tmp, "const10.csv"), "w") as fh:
            fh.write("seconds,speed_mps\n")
            for s in range(120):
                fh.write("%d,10.0\n" % s)
        self.lib = ProfileLibrary(cycle_dir=self.tmp)
        self.need, _ = self.lib.leg_energy("const10", 10.0, "ev")
        self.batt = self.need * battery_mult
        self.plug_kw = plug_kw
        self.trucks = [Truck(id="T1", powertrain="ev",
                             battery_kwh=self.batt, depot="A")]
        self.tasks = {"T1": [
            Task(task_id="T1-1", origin="A", dest="B",
                 earliest_start_min=8 * 60.0, latest_end_min=20 * 60.0,
                 service_min=0.0),
            Task(task_id="T1-2", origin="B", dest="A",
                 earliest_start_min=10 * 60.0, latest_end_min=20 * 60.0,
                 service_min=0.0)]}
        self.legs = LegTable([Leg("A", "B", "*", 10.0, 60.0, "const10"),
                              Leg("B", "A", "*", 10.0, 60.0, "const10")])
        self.sites = [ChargerSite("S1", "A", n_plugs, plug_kw)]

    def sim(self, sites=None, config=None):
        s = FleetDaySim(self.trucks, self.tasks, self.legs,
                        self.sites if sites is None else sites,
                        _tariff(), profiles=self.lib,
                        config=config or SimConfig())
        s.run()
        return s

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def _numeric_duration_min(add_kwh, batt_kw, battery_kwh, s0,
                          knee=KNEE, end=END, n=40000):
    """Midpoint-rule integration of dSOC * E / P(SOC) - the independent
    check the closed form has to reproduce."""
    s1 = s0 + add_kwh / battery_kwh
    ds = (s1 - s0) / n
    total = 0.0
    for i in range(n):
        s = s0 + (i + 0.5) * ds
        total += ds * battery_kwh / (taper_power_frac(s, knee, end) * batt_kw)
    return total * 60.0


class _TaperOnMixin:
    """Sets the module constants for one test and always restores them."""

    def enable(self, knee=KNEE, end=END):
        self._saved = (engine.TAPER_ENABLED, engine.TAPER_KNEE_SOC_FRAC,
                       engine.TAPER_END_KW_FRAC)
        self.addCleanup(self._restore)
        engine.TAPER_ENABLED = True
        engine.TAPER_KNEE_SOC_FRAC = knee
        engine.TAPER_END_KW_FRAC = end

    def _restore(self):
        (engine.TAPER_ENABLED, engine.TAPER_KNEE_SOC_FRAC,
         engine.TAPER_END_KW_FRAC) = self._saved


class TestDefaultsAndDisabledPath(unittest.TestCase):
    def test_taper_is_off_by_default(self):
        self.assertIs(engine.TAPER_ENABLED, False)

    def test_disabled_helpers_are_the_legacy_expressions_bitwise(self):
        for add, kw, batt, soc in ((56.5, 350.0, 565.0, 0.10),
                                   (120.0, 100.0, 400.0, 0.85),
                                   (0.0, 350.0, 565.0, 0.99),
                                   (7.3, 150.0, 300.0, 0.795)):
            self.assertEqual(charge_duration_min(add, kw, batt, soc),
                             add / kw * 60.0)
        for dur, kw, batt, soc in ((45.0, 350.0, 565.0, 0.10),
                                   (0.0, 100.0, 400.0, 0.85),
                                   (610.0, 150.0, 300.0, 0.90)):
            self.assertEqual(charge_energy_in_min(dur, kw, batt, soc),
                             dur / 60.0 * kw)

    def test_disabled_sim_reproduces_constant_power_arithmetic(self):
        # Regression lock: with the taper off every charge session lasts
        # exactly energy / plug_kw and every billing interval carries
        # exactly plug_kw / CHARGER_EFF - the pre-taper contract.
        sc = _Scenario()
        try:
            sim = sc.sim()
            rows = [r for r in sim.trucks["T1"].rows if r["event"] == "charge"]
            self.assertTrue(rows)
            for r in rows:
                # places=9 only because end_min = start_min + dur and the
                # re-subtraction gives up the last ulp; the expression
                # itself is locked bit-for-bit by the helper test above
                self.assertAlmostEqual(r["end_min"] - r["start_min"],
                                       r["energy_kwh"] / sc.plug_kw * 60.0,
                                       places=9)
            for _a, _b, kw in sim.sites["S1"].intervals:
                self.assertEqual(kw, sc.plug_kw / CHARGER_EFF)
        finally:
            sc.cleanup()


class TestPowerCurve(unittest.TestCase):
    def test_shape_flat_then_linear(self):
        self.assertEqual(taper_power_frac(0.0, KNEE, END), 1.0)
        self.assertEqual(taper_power_frac(KNEE, KNEE, END), 1.0)
        self.assertAlmostEqual(taper_power_frac(1.0, KNEE, END), END,
                               places=12)
        mid = KNEE + (1.0 - KNEE) / 2.0
        self.assertAlmostEqual(taper_power_frac(mid, KNEE, END),
                               1.0 - (1.0 - END) / 2.0, places=12)
        # clamped outside [0, 1]
        self.assertEqual(taper_power_frac(-0.5, KNEE, END), 1.0)
        self.assertAlmostEqual(taper_power_frac(1.7, KNEE, END), END,
                               places=12)

    def test_parameter_validation(self):
        with self.assertRaises(ValueError):
            charge_duration_min(10.0, 350.0, 565.0, 0.1, enabled=True,
                                knee=1.0)
        with self.assertRaises(ValueError):
            charge_duration_min(10.0, 350.0, 565.0, 0.1, enabled=True,
                                knee=-0.1)
        with self.assertRaises(ValueError):
            charge_duration_min(10.0, 350.0, 565.0, 0.1, enabled=True,
                                end_frac=0.0)
        with self.assertRaises(ValueError):
            charge_duration_min(10.0, 350.0, 565.0, 0.1, enabled=True,
                                end_frac=1.5)


class TestClosedFormIntegral(unittest.TestCase, _TaperOnMixin):
    CASES = (
        # (soc_start, add_kwh, batt_kw, battery_kwh)  -- E = 565 kWh pack
        (0.10, 396.0, 350.0, 565.0),    # crosses the knee, ends at 0.80
        (0.15, 424.0, 350.0, 565.0),    # crosses the knee, ends above it
        (0.85, 84.75, 350.0, 565.0),    # entirely inside the taper
        (0.20, 113.0, 350.0, 565.0),    # entirely below the knee
        (0.50, 226.0, 150.0, 565.0),    # slower plug, crosses the knee
    )

    def test_closed_form_matches_numerical_integration(self):
        self.enable()
        for s0, add, kw, batt in self.CASES:
            closed = charge_duration_min(add, kw, batt, s0)
            numeric = _numeric_duration_min(add, kw, batt, s0)
            self.assertGreater(numeric, 0.0)
            self.assertLess(abs(closed - numeric) / numeric, 1e-3,
                            "case %r: closed %f vs numeric %f"
                            % ((s0, add, kw, batt), closed, numeric))

    def test_pure_cc_window_is_exactly_the_legacy_value(self):
        self.enable()
        # entirely below the knee -> the taper must not change anything
        self.assertAlmostEqual(charge_duration_min(113.0, 350.0, 565.0, 0.20),
                               113.0 / 350.0 * 60.0, places=9)

    def test_inverse_round_trips(self):
        self.enable()
        for s0, add, kw, batt in self.CASES:
            dur = charge_duration_min(add, kw, batt, s0)
            back = charge_energy_in_min(dur, kw, batt, s0)
            self.assertAlmostEqual(back, add, places=6)

    def test_hand_checked_taper_only_window(self):
        # 0.80 -> 1.00 on a 565 kWh pack at 350 kW: analytic value is
        # E/(P0 k) * ln(1/end) with k = (1-end)/(1-knee) = 3.25
        self.enable()
        k = (1.0 - END) / (1.0 - KNEE)
        expect = 565.0 / (350.0 * k) * math.log(1.0 / END) * 60.0
        got = charge_duration_min(565.0 * 0.20, 350.0, 565.0, KNEE)
        self.assertAlmostEqual(got, expect, places=9)


class TestMonotonicityAndEdges(unittest.TestCase, _TaperOnMixin):
    def test_taper_never_shortens_and_lengthens_above_the_knee(self):
        self.enable()
        batt, kw = 565.0, 350.0
        for s0 in (0.05, 0.30, 0.60, 0.79, 0.80, 0.90, 0.99):
            for add in (5.0, 50.0, 150.0, batt * (1.0 - s0)):
                legacy = add / kw * 60.0
                on = charge_duration_min(add, kw, batt, s0)
                if s0 + add / batt <= KNEE + 1e-12:
                    self.assertAlmostEqual(on, legacy, places=9)
                else:
                    self.assertGreater(on, legacy)

    def test_duration_monotonic_in_added_energy(self):
        self.enable()
        prev = -1.0
        for add in (0.0, 1.0, 10.0, 100.0, 200.0, 300.0, 400.0, 452.0):
            dur = charge_duration_min(add, 350.0, 565.0, 0.10)
            self.assertGreater(dur, prev)
            prev = dur

    def test_zero_and_negative_energy(self):
        self.enable()
        self.assertEqual(charge_duration_min(0.0, 350.0, 565.0, 0.5), 0.0)
        self.assertEqual(charge_energy_in_min(0.0, 350.0, 565.0, 0.5), 0.0)
        # negative add_kwh keeps the legacy (negative) convention rather
        # than silently clamping, so a caller bug stays visible
        self.assertLess(charge_duration_min(-5.0, 350.0, 565.0, 0.5), 0.0)

    def test_start_already_above_knee(self):
        self.enable()
        dur = charge_duration_min(28.25, 350.0, 565.0, 0.90)  # 0.90 -> 0.95
        self.assertGreater(dur, 28.25 / 350.0 * 60.0)
        # average power over [0.90, 0.95] must sit between the endpoints
        avg_frac = (28.25 / 350.0 * 60.0) / dur
        self.assertLess(avg_frac, taper_power_frac(0.90, KNEE, END))
        self.assertGreater(avg_frac, taper_power_frac(0.95, KNEE, END))

    def test_overshoot_beyond_full_pack_stays_finite(self):
        self.enable()
        # 0.90 SOC + 0.30 pack asked for: the ramp would cross zero power
        # past 100% SOC, so the overshoot is billed at the end power
        dur = charge_duration_min(565.0 * 0.30, 350.0, 565.0, 0.90)
        self.assertTrue(math.isfinite(dur))
        full = charge_duration_min(565.0 * 0.10, 350.0, 565.0, 0.90)
        tail = 565.0 * 0.20 / (350.0 * END) * 60.0
        self.assertAlmostEqual(dur, full + tail, places=9)

    def test_end_frac_one_degenerates_to_constant_power(self):
        self.enable(end=1.0)
        self.assertAlmostEqual(charge_duration_min(400.0, 350.0, 565.0, 0.1),
                               400.0 / 350.0 * 60.0, places=9)

    def test_energy_in_min_saturates_at_full_pack(self):
        self.enable()
        got = charge_energy_in_min(10000.0, 350.0, 565.0, 0.10)
        self.assertAlmostEqual(got, 565.0 * 0.90, places=9)


class TestSimIntegration(unittest.TestCase, _TaperOnMixin):
    def _charges(self, sim):
        return [r for r in sim.trucks["T1"].rows if r["event"] == "charge"]

    def test_sessions_get_longer_energy_and_count_unchanged(self):
        sc = _Scenario()          # overnight top-up crosses the knee
        try:
            base = sc.sim()
            base_rows = self._charges(base)
            base_n_iv = len(base.sites["S1"].intervals)
            base_occ = sum(b - a for a, b, _ in base.sites["S1"].intervals)
            self.enable()
            on = sc.sim()
            on_rows = self._charges(on)
            self.assertEqual(len(on_rows), len(base_rows))
            self.assertEqual(len(on.sites["S1"].intervals), base_n_iv)
            longer = 0
            for r0, r1 in zip(base_rows, on_rows):
                self.assertAlmostEqual(r1["energy_kwh"], r0["energy_kwh"],
                                       places=9)
                d0 = r0["end_min"] - r0["start_min"]
                d1 = r1["end_min"] - r1["start_min"]
                self.assertGreaterEqual(d1, d0 - 1e-9)
                if d1 > d0 + 1e-9:
                    longer += 1
            self.assertGreater(longer, 0)
            on_occ = sum(b - a for a, b, _ in on.sites["S1"].intervals)
            self.assertGreater(on_occ, base_occ)
        finally:
            sc.cleanup()

    def test_grid_energy_invariant_holds_with_taper(self):
        sc = _Scenario()
        try:
            self.enable()
            sim = sc.sim()
            s = sim.summary()
            self.assertGreater(s["battery_kwh_charged"], 0.0)
            self.assertAlmostEqual(s["grid_kwh_day"],
                                   s["battery_kwh_charged"] / CHARGER_EFF,
                                   places=6)
            # per-interval power never exceeds the plug ceiling
            for _a, _b, kw in sim.sites["S1"].intervals:
                self.assertLessEqual(kw, sc.plug_kw / CHARGER_EFF + 1e-9)
        finally:
            sc.cleanup()

    def test_grid_energy_invariant_survives_horizon_truncation(self):
        sc = _Scenario()
        try:
            self.enable()
            slow = [ChargerSite("S1", "A", 1, 0.005)]  # cannot finish in 48 h
            sim = sc.sim(sites=slow)
            s = sim.summary()
            self.assertGreater(s["battery_kwh_charged"], 0.0)
            self.assertAlmostEqual(s["grid_kwh_day"],
                                   s["battery_kwh_charged"] / CHARGER_EFF,
                                   places=6)
            for _a, b, _kw in sim.sites["S1"].intervals:
                self.assertLessEqual(b, sim.cfg.max_time_min + 1e-9)
        finally:
            sc.cleanup()

    def test_deterministic_under_taper(self):
        sc = _Scenario()
        try:
            self.enable()
            a = sc.sim().timeline_rows()
            b = sc.sim().timeline_rows()
            self.assertEqual(a, b)
        finally:
            sc.cleanup()

    def test_smart_policy_runs_and_lengthens_sessions(self):
        sc = _Scenario()
        try:
            cfg = lambda: SimConfig(charge_policy="smart_baseline")  # noqa
            base = sc.sim(config=cfg())
            base_occ = sum(b - a for a, b, _ in base.sites["S1"].intervals)
            self.enable()
            on = sc.sim(config=cfg())
            on_occ = sum(b - a for a, b, _ in on.sites["S1"].intervals)
            self.assertGreater(base_occ, 0.0)
            self.assertGreater(on_occ, base_occ)
            s = on.summary()
            self.assertAlmostEqual(s["grid_kwh_day"],
                                   s["battery_kwh_charged"] / CHARGER_EFF,
                                   places=6)
        finally:
            sc.cleanup()

    def test_module_constants_restored_after_tests(self):
        # cheap guard against a leaked global breaking the other 201 tests
        self.assertIs(engine.TAPER_ENABLED, False)


if __name__ == "__main__":
    unittest.main()
