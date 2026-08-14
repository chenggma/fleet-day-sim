"""Uncertainty quantification for the fleetops representative day (Track 1).

Modules:
    harness    - run the representative day with parameter overrides
    tornado    - one-at-a-time sweeps -> tornado.csv + per-metric SVGs
    band       - stratified 200-sample probabilistic band -> band.csv
    run_all    - orchestrates tornado + band and writes UQ.md
    crosscheck_fastsim - FASTSim-in-the-loop leg check (run with the
                         demos/.venv python; writes leg_crosscheck.csv)

All parameter ranges are ASSUMED-RANGE (documented plausible ranges, not
measured distributions); every output file restates them in its header.
"""
