"""Task B: probabilistic band - 200 deterministic joint samples.

Sampling method (latin-hypercube-lite, stdlib only, documented):
  * one random.Random(SEED) instance, SEED = 20260725;
  * for each parameter IN harness.PARAM_ORDER (fixed order): draw one
    uniform offset inside each of N equal strata of [0,1) - stratum i
    contributes u_i = (i + rand()) / N - then shuffle the list of N
    stratified values with the same Random instance;
  * parameter value = lo + u * (hi - lo).
  Each parameter's marginal therefore hits every stratum exactly once
  (the latin-hypercube property per dimension); the joint pairing is
  the random shuffle. Fully deterministic: same seed -> byte-identical
  band.csv.

All 9 parameters are sampled jointly, including bsfc_g_per_kwh, and the
depot-only ev20 smart_baseline day is evaluated. bsfc CANNOT affect an
all-EV day - it is retained as a NEGATIVE CONTROL: its rank correlation
with every metric estimates the noise floor of the correlation
estimates themselves.

Rank correlation: Spearman rho (Pearson on average ranks, ties get the
mean rank), stdlib math only.
"""

from __future__ import annotations

import math
import os
import random
from typing import Dict, List, Sequence

from . import harness

SEED = 20260725
N_SAMPLES = 200
METRIC_KEYS = ["completion_pct", "cost_usd_day", "grid_kwh_day"]
CONTEXT_KEYS = ["n_late", "queue_wait_min_total", "n_stranded",
                "n_returned_low_soc", "n_horizon_incomplete"]


def sample_matrix(n: int = N_SAMPLES, seed: int = SEED) -> List[Dict]:
    """-> list of n {param: value} dicts (stratified per parameter)."""
    rng = random.Random(seed)
    cols: Dict[str, List[float]] = {}
    for name in harness.PARAM_ORDER:
        lo, hi, _base, _unit, _note = harness.RANGES[name]
        us = [(i + rng.random()) / n for i in range(n)]
        rng.shuffle(us)
        cols[name] = [lo + u * (hi - lo) for u in us]
    return [{name: cols[name][i] for name in harness.PARAM_ORDER}
            for i in range(n)]


def evaluate(samples: Sequence[Dict]) -> List[Dict]:
    out = []
    for s in samples:
        m = harness.run_representative_day(dict(s))
        out.append(m)
    return out


def band_csv_text(samples: Sequence[Dict],
                  results: Sequence[Dict],
                  seed: int = SEED) -> str:
    """Deterministic CSV text (byte-identical for identical inputs)."""
    lines = [
        "# band.csv - %d joint stratified samples "
        "(latin-hypercube-lite, see fleetops/uq/band.py docstring), "
        "seed=%d, stdlib random only" % (len(samples), seed),
        "# day: representative depot-only ev20 smart_baseline",
        "# All ranges ASSUMED-RANGE (documented plausible bounds, not "
        "measured distributions), sampled UNIFORM:",
    ]
    for name in harness.PARAM_ORDER:
        lo, hi, base, unit, note = harness.RANGES[name]
        lines.append("#   ASSUMED-RANGE %s: %g .. %g %s (baseline %g; %s)"
                     % (name, lo, hi, unit, base, note))
    lines.append("# bsfc_g_per_kwh is a NEGATIVE CONTROL here: it cannot "
                 "affect the all-EV day; its rank correlation estimates "
                 "the noise floor.")
    cols = (["sample"] + list(harness.PARAM_ORDER) + METRIC_KEYS
            + CONTEXT_KEYS)
    lines.append(",".join(cols))
    for i, (s, m) in enumerate(zip(samples, results)):
        row = [str(i)]
        row += ["%.10g" % s[name] for name in harness.PARAM_ORDER]
        row += ["%.10g" % m[k] for k in METRIC_KEYS]
        row += ["%.10g" % m[k] for k in CONTEXT_KEYS]
        lines.append(",".join(row))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# stats (stdlib)
# ---------------------------------------------------------------------------
def percentile(values: Sequence[float], p: float) -> float:
    """Linear interpolation between order statistics (numpy 'linear')."""
    xs = sorted(values)
    if not xs:
        raise ValueError("empty")
    k = (len(xs) - 1) * p / 100.0
    f = math.floor(k)
    c = min(f + 1, len(xs) - 1)
    return xs[int(f)] + (xs[int(c)] - xs[int(f)]) * (k - f)


def _avg_ranks(values: Sequence[float]) -> List[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while (j + 1 < len(order)
               and values[order[j + 1]] == values[order[i]]):
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float:
    rx, ry = _avg_ranks(xs), _avg_ranks(ys)
    n = len(rx)
    mx, my = sum(rx) / n, sum(ry) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx <= 0 or syy <= 0:
        return 0.0
    return sxy / math.sqrt(sxx * syy)


def stats(samples: Sequence[Dict], results: Sequence[Dict]) -> Dict:
    out = {"percentiles": {}, "spearman": {}}
    for k in METRIC_KEYS:
        vals = [m[k] for m in results]
        out["percentiles"][k] = {p: percentile(vals, p)
                                 for p in (10, 50, 90)}
        out["spearman"][k] = {
            name: spearman([s[name] for s in samples], vals)
            for name in harness.PARAM_ORDER}
    return out


def main(out_dir: str = harness.UQ_DIR, n: int = N_SAMPLES,
         seed: int = SEED):
    samples = sample_matrix(n, seed)
    results = evaluate(samples)
    with open(os.path.join(out_dir, "band.csv"), "w") as fh:
        fh.write(band_csv_text(samples, results, seed))
    return samples, results, stats(samples, results)


if __name__ == "__main__":
    main()
