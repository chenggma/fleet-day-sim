"""Deterministic unit tests for the road-load drive-cycle energy model.

Run from the repository root with:
    python3 -m unittest tests.test_roadload -v
"""

from __future__ import annotations

import math
import os
import sys
import unittest
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from roadload import (  # noqa: E402
    AIR_DENSITY,
    CLASS8_DIESEL,
    CLASS8_EV,
    GRAVITY,
    PASSENGER_CAR_ICE,
    Cycle,
    constant_speed,
    hill_out_and_back,
    simulate,
    stop_and_go,
    trapezoid,
)


class TestRoadLoad(unittest.TestCase):
    def test_00_zero_speed(self):
        """At standstill (v=0, a=0) the EV draws exactly aux power and the
        diesel burns exactly the idle fuel rate."""
        cyc = Cycle(dt=1.0, speeds=[0.0, 0.0, 0.0])
        ev = simulate(cyc, CLASS8_EV, keep_traces=True)
        for source_kw in ev.traces["source_kw"]:
            self.assertEqual(source_kw, CLASS8_EV.aux_kw)
        diesel = simulate(cyc, CLASS8_DIESEL, keep_traces=True)
        # Engine power is aux only; the resulting bsfc fuel rate is below
        # the idle floor, so each step burns exactly idle_fuel_g_per_s.
        for p_eng_kw in diesel.traces["source_kw"]:
            fuel_gps = max(
                CLASS8_DIESEL.idle_fuel_g_per_s,
                CLASS8_DIESEL.bsfc_g_per_kwh * p_eng_kw / 3600.0,
            )
            self.assertEqual(fuel_gps, CLASS8_DIESEL.idle_fuel_g_per_s)
        self.assertAlmostEqual(
            diesel.fuel_g,
            CLASS8_DIESEL.idle_fuel_g_per_s * cyc.duration_s,
            places=12,
        )

    def test_01_analytic_constant_speed_ev(self):
        """Closed-form battery power at constant speed on flat ground matches
        simulate() total energy within 1e-6 relative."""
        v = 26.82  # m/s
        duration = 1200.0  # s
        p = CLASS8_EV
        cyc = constant_speed(v, duration)
        res = simulate(cyc, p)
        # Closed form: theta = 0, a = 0.
        f_roll = p.crr * p.mass_kg * GRAVITY
        f_aero = 0.5 * AIR_DENSITY * p.cd * p.frontal_area_m2 * v * v
        p_wheel_kw = (f_roll + f_aero) * v / 1000.0
        p_batt_kw = p_wheel_kw / p.drivetrain_eff + p.aux_kw
        expected_kwh = p_batt_kw * cyc.duration_s / 3600.0
        self.assertLess(abs(res.energy_kwh - expected_kwh) / expected_kwh, 1e-6)

    def test_02_magnitude_ev(self):
        """CLASS8_EV at steady 60 mph on flat ground lands in a plausible
        kWh/mi band (hand value with these presets is about 2.33)."""
        res = simulate(constant_speed(26.82, 1200), CLASS8_EV)
        self.assertGreater(res.kwh_per_mile, 1.5)
        self.assertLess(res.kwh_per_mile, 2.8)

    def test_03_magnitude_diesel(self):
        """CLASS8_DIESEL at steady 60 mph lands in a plausible mpg band
        (hand value with these presets is about 5.9)."""
        res = simulate(constant_speed(26.82, 1200), CLASS8_DIESEL)
        self.assertGreater(res.mpg, 5.0)
        self.assertLess(res.mpg, 8.5)

    def test_04_mass_monotonicity(self):
        """Heavier vehicle => strictly higher kWh/mi on the same cycle."""
        cyc = stop_and_go(13.4, 0.8, 1.0, 45, 25, 5)
        values = []
        for mass in (20000.0, 30000.0, 40000.0):
            p = replace(CLASS8_EV, mass_kg=mass)
            values.append(simulate(cyc, p).kwh_per_mile)
        self.assertLess(values[0], values[1])
        self.assertLess(values[1], values[2])

    def test_05_grade_monotonicity(self):
        """Steeper constant climb => strictly higher energy."""
        values = []
        for grade in (0.00, 0.02, 0.04):
            cyc = constant_speed(15.0, 600.0, grade=grade)
            values.append(simulate(cyc, CLASS8_EV).energy_kwh)
        self.assertLess(values[0], values[1])
        self.assertLess(values[1], values[2])

    def test_06_regen_effectiveness(self):
        """With regen enabled, stop-and-go net energy is strictly lower and
        regen_kwh is positive."""
        cyc = stop_and_go(13.4, 0.8, 1.0, 45, 25, 10)
        with_regen = simulate(cyc, CLASS8_EV)
        no_regen = simulate(cyc, replace(CLASS8_EV, regen_eff=0.0))
        self.assertLess(with_regen.energy_kwh, no_regen.energy_kwh)
        self.assertGreater(with_regen.regen_kwh, 0.0)
        self.assertEqual(no_regen.regen_kwh, 0.0)

    def test_07_downhill_conservation(self):
        """On a steady descent the recovered energy never exceeds the
        potential-energy drop times regen efficiency."""
        v = 15.0  # m/s
        t = 600.0  # s
        grade = 0.04
        p = CLASS8_EV
        cyc = constant_speed(v, t, grade=-grade)
        res = simulate(cyc, p, keep_traces=True)
        # Wheel power must be negative throughout for this check to be tight.
        self.assertTrue(all(w < 0.0 for w in res.traces["wheel_kw"]))
        height_drop = v * t * math.sin(math.atan(grade))  # meters
        pe_kwh = p.mass_kg * GRAVITY * height_drop / 3.6e6
        self.assertGreater(res.regen_kwh, 0.0)
        self.assertLessEqual(res.regen_kwh, pe_kwh * p.regen_eff + 1e-6)

    def test_08_hill_round_trip(self):
        """An out-and-back hill at constant speed costs at least as much net
        energy as the same time on flat ground (losses are not fully
        recovered)."""
        hill = simulate(hill_out_and_back(15.0, 0.02, 600.0), CLASS8_EV)
        flat = simulate(constant_speed(15.0, 1200.0), CLASS8_EV)
        self.assertGreaterEqual(hill.energy_kwh, flat.energy_kwh)

    def test_09_regen_power_cap(self):
        """Hard braking from freeway speed engages the regen power clamp:
        battery power never goes below -regen_power_limit_kw + aux_kw."""
        p = CLASS8_EV
        # dt = 1 s; second step has v = 26.82 m/s with a = -2.5 m/s^2.
        cyc = Cycle(dt=1.0, speeds=[29.32, 26.82, 24.32])
        res = simulate(cyc, p, keep_traces=True)
        floor_kw = -p.regen_power_limit_kw + p.aux_kw
        min_source = min(res.traces["source_kw"])
        self.assertGreaterEqual(min_source, floor_kw - 1e-6)
        # The clamp actually engaged: the unclamped regen power at the
        # braking step would be far below the floor.
        i = res.traces["a"].index(min(res.traces["a"]))
        unclamped_kw = res.traces["wheel_kw"][i] * p.regen_eff + p.aux_kw
        self.assertLess(unclamped_kw, floor_kw - 100.0)

    def test_10_diesel_floor_and_monotonicity(self):
        """During braking and dwell the diesel fuel rate equals idle exactly;
        cumulative fuel is non-decreasing and the total is positive."""
        p = CLASS8_DIESEL
        cyc = stop_and_go(13.4, 0.8, 1.0, 45, 25, 3)
        res = simulate(cyc, p, keep_traces=True)
        cumulative = 0.0
        prev_cumulative = 0.0
        for v, a, p_eng_kw in zip(
            res.traces["v"], res.traces["a"], res.traces["source_kw"]
        ):
            fuel_gps = max(p.idle_fuel_g_per_s, p.bsfc_g_per_kwh * p_eng_kw / 3600.0)
            if a < 0.0 or v <= 1e-3:  # braking or dwell steps
                self.assertEqual(fuel_gps, p.idle_fuel_g_per_s)
            cumulative += fuel_gps * cyc.dt
            self.assertGreaterEqual(cumulative, prev_cumulative)
            prev_cumulative = cumulative
        self.assertGreater(res.fuel_g, 0.0)
        self.assertAlmostEqual(res.fuel_g, cumulative, places=9)

    def test_11_congestion_differential(self):
        """The urban/freeway per-mile energy ratio is lower for the EV than
        for the diesel because regen recovers part of the braking energy."""
        freeway = constant_speed(26.82, 1200)
        urban = stop_and_go(13.4, 0.8, 1.0, 45, 25, 40)
        ev_free = simulate(freeway, CLASS8_EV)
        ev_urb = simulate(urban, CLASS8_EV)
        d_free = simulate(freeway, CLASS8_DIESEL)
        d_urb = simulate(urban, CLASS8_DIESEL)
        ratio_ev = ev_urb.kwh_per_mile / ev_free.kwh_per_mile
        ratio_diesel = (d_urb.fuel_gal / d_urb.distance_miles) / (
            d_free.fuel_gal / d_free.distance_miles
        )
        self.assertLess(ratio_ev, ratio_diesel)

    def test_12_negative_speed_rejected(self):
        """Negative speeds are rejected at Cycle construction: the force
        model is not sign-correct for reverse motion and would otherwise
        create energy from nothing (aero drag would push the vehicle)."""
        with self.assertRaises(ValueError):
            Cycle(dt=1.0, speeds=[10.0, -0.1, 10.0])

    def test_13_nonpositive_dt_rejected(self):
        with self.assertRaises(ValueError):
            Cycle(dt=0.0, speeds=[1.0])
        with self.assertRaises(ValueError):
            Cycle(dt=-1.0, speeds=[1.0])

    def test_14_trapezoid_rejects_nonpositive_rates(self):
        """accel <= 0 / decel <= 0 used to hang forever; now ValueError."""
        with self.assertRaises(ValueError):
            trapezoid(13.4, 0.0, 1.0, 10, 5)
        with self.assertRaises(ValueError):
            trapezoid(13.4, 0.8, 0.0, 10, 5)
        with self.assertRaises(ValueError):
            stop_and_go(13.4, -0.5, 1.0, 10, 5, 2)

    def test_15_gasoline_fuel_density(self):
        """PASSENGER_CAR_ICE uses gasoline density (2820 g/gal), not the
        diesel default (3179 g/gal): mpg at steady 60 mph lands near the
        hand value of ~43.5, not the diesel-density-inflated ~49."""
        self.assertEqual(PASSENGER_CAR_ICE.fuel_g_per_gal, 2820.0)
        res = simulate(constant_speed(26.82, 1200.0), PASSENGER_CAR_ICE)
        self.assertGreater(res.mpg, 38.0)
        self.assertLess(res.mpg, 48.0)


if __name__ == "__main__":
    unittest.main()
