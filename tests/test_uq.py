"""Tests for the Track-1 UQ harness (fleetops/uq/)."""

import csv
import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import fleetops.engine as engine  # noqa: E402
from fleetops.uq import band, harness  # noqa: E402

UQ_DIR = os.path.join(REPO, "fleetops", "uq")


class TestHarness(unittest.TestCase):
    def test_unknown_override_rejected(self):
        with self.assertRaises(ValueError):
            harness.run_representative_day({"nope": 1.0})

    def test_deterministic_rerun(self):
        """Engine is RNG-free: identical inputs -> identical floats."""
        ov = {"mass_kg": 30000.0, "charger_eff": 0.88,
              "battery_kwh": 500.0}
        a = harness.run_representative_day(ov)
        b = harness.run_representative_day(ov)
        self.assertEqual(a, b)

    def test_charger_eff_restored(self):
        before = engine.CHARGER_EFF
        harness.run_representative_day({"charger_eff": 0.85})
        self.assertEqual(engine.CHARGER_EFF, before)

    def test_mass_monotonic(self):
        """Tornado sanity: heavier truck -> more traction energy."""
        lo = harness.run_representative_day({"mass_kg": 25000.0})
        base = harness.run_representative_day()
        hi = harness.run_representative_day({"mass_kg": 36000.0})
        self.assertLess(lo["battery_kwh_driven"],
                        base["battery_kwh_driven"])
        self.assertLess(base["battery_kwh_driven"],
                        hi["battery_kwh_driven"])
        self.assertLess(lo["grid_kwh_day"], base["grid_kwh_day"])
        self.assertLess(base["grid_kwh_day"], hi["grid_kwh_day"])

    def test_crr_monotonic(self):
        lo = harness.run_representative_day({"crr": 0.0048})
        hi = harness.run_representative_day({"crr": 0.0072})
        self.assertLess(lo["battery_kwh_driven"],
                        hi["battery_kwh_driven"])

    def test_charger_eff_moves_grid_not_battery(self):
        """Charger efficiency is grid-side only: battery kWh driven is
        untouched; grid kWh scales inversely."""
        base = harness.run_representative_day()
        worse = harness.run_representative_day({"charger_eff": 0.85})
        self.assertAlmostEqual(base["battery_kwh_driven"],
                               worse["battery_kwh_driven"])
        self.assertGreater(worse["grid_kwh_day"], base["grid_kwh_day"])

    def test_bsfc_scales_diesel_cost(self):
        lo = harness.run_representative_day({"bsfc_g_per_kwh": 190.0},
                                            n_ev=0)
        hi = harness.run_representative_day({"bsfc_g_per_kwh": 230.0},
                                            n_ev=0)
        self.assertLess(lo["diesel_usd_day"], hi["diesel_usd_day"])
        self.assertEqual(lo["grid_kwh_day"], 0.0)


class TestSampling(unittest.TestCase):
    def test_matrix_deterministic(self):
        a = band.sample_matrix(200, band.SEED)
        b = band.sample_matrix(200, band.SEED)
        self.assertEqual(a, b)

    def test_matrix_seed_sensitivity(self):
        a = band.sample_matrix(200, band.SEED)
        b = band.sample_matrix(200, band.SEED + 1)
        self.assertNotEqual(a, b)

    def test_bounds_and_stratification(self):
        """Every value inside its ASSUMED-RANGE; every parameter's
        marginal hits each of the n strata exactly once (the
        latin-hypercube property)."""
        n = 200
        samples = band.sample_matrix(n, band.SEED)
        for name in harness.PARAM_ORDER:
            lo, hi, _b, _u, _n = harness.RANGES[name]
            vals = [s[name] for s in samples]
            self.assertTrue(all(lo <= v <= hi for v in vals), name)
            strata = sorted(min(int((v - lo) / (hi - lo) * n), n - 1)
                            for v in vals)
            self.assertEqual(strata, list(range(n)), name)

    def test_band_csv_byte_identical(self):
        """Same seed -> byte-identical CSV text, including the sim
        results (small n so the test stays fast)."""
        s1 = band.sample_matrix(6, band.SEED)
        s2 = band.sample_matrix(6, band.SEED)
        t1 = band.band_csv_text(s1, band.evaluate(s1), band.SEED)
        t2 = band.band_csv_text(s2, band.evaluate(s2), band.SEED)
        self.assertEqual(t1.encode(), t2.encode())


class TestStats(unittest.TestCase):
    def test_percentile(self):
        xs = list(range(1, 11))  # 1..10
        self.assertAlmostEqual(band.percentile(xs, 50), 5.5)
        self.assertAlmostEqual(band.percentile(xs, 10), 1.9)
        self.assertAlmostEqual(band.percentile(xs, 90), 9.1)
        self.assertEqual(band.percentile([7.0], 90), 7.0)

    def test_spearman(self):
        xs = [1.0, 2.0, 3.0, 4.0, 5.0]
        self.assertAlmostEqual(band.spearman(xs, [2, 4, 6, 8, 10]), 1.0)
        self.assertAlmostEqual(band.spearman(xs, [10, 8, 6, 4, 2]), -1.0)
        # constant output -> defined as 0, not NaN
        self.assertEqual(band.spearman(xs, [3, 3, 3, 3, 3]), 0.0)


class TestShippedArtifacts(unittest.TestCase):
    """The committed UQ outputs must exist and stay structurally sound."""

    def _data_rows(self, path):
        with open(path) as fh:
            lines = [ln for ln in fh if not ln.startswith("#")]
        return list(csv.DictReader(lines))

    def test_tornado_csv(self):
        rows = self._data_rows(os.path.join(UQ_DIR, "tornado.csv"))
        self.assertEqual(len(rows), len(harness.PARAM_ORDER))
        self.assertEqual(sorted(r["param"] for r in rows),
                         sorted(harness.PARAM_ORDER))
        for r in rows:  # numeric columns parse
            float(r["cost_usd_day_swing"])
            float(r["grid_kwh_day_swing"])
            float(r["completion_pct_swing"])

    def test_band_csv(self):
        path = os.path.join(UQ_DIR, "band.csv")
        rows = self._data_rows(path)
        self.assertEqual(len(rows), band.N_SAMPLES)
        for k in harness.PARAM_ORDER + band.METRIC_KEYS:
            self.assertIn(k, rows[0])
        with open(path) as fh:
            head = fh.read(2000)
        self.assertIn("ASSUMED-RANGE", head)
        self.assertIn("seed=%d" % band.SEED, head)

    def test_leg_crosscheck_csv(self):
        rows = self._data_rows(os.path.join(UQ_DIR,
                                            "leg_crosscheck.csv"))
        self.assertGreater(len(rows), 0)
        for r in rows:
            rl = float(r["roadload_kwh"])
            fs = float(r["fastsim_kwh"])
            d = float(r["delta_pct"])
            self.assertAlmostEqual(d, 100.0 * (rl - fs) / fs, places=6)

    def test_svgs_exist(self):
        for key, _l, _u, _f in __import__(
                "fleetops.uq.tornado", fromlist=["METRICS"]).METRICS:
            path = os.path.join(UQ_DIR, "tornado_%s.svg" % key)
            with open(path) as fh:
                head = fh.read(200)
            self.assertTrue(head.startswith("<svg"), path)

    def test_uq_md_exists_and_labeled(self):
        with open(os.path.join(UQ_DIR, "UQ.md")) as fh:
            text = fh.read()
        self.assertIn("ASSUMED-RANGE", text)
        self.assertIn("NEGATIVE CONTROL", text)


if __name__ == "__main__":
    unittest.main()
