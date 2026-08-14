# UQ.md - uncertainty quantification for the representative fleet day (Track 1)

Generated 2026-07-25 by `python3 -m fleetops.uq.run_all` (tasks A+B recomputed in-process) after `demos/.venv/bin/python -m fleetops.uq.crosscheck_fastsim` (task C). Every number below was produced by those scripts in this session. The fleet-day engine is RNG-free and the sampler is seeded (seed=20260725), so reruns are byte-identical.

Anchor day: REPRESENTATIVE depot-only, 20/20 trucks EV, smart_baseline policy (the shipped representative scenario - NOT customer data). Baseline metrics this session: completion 100.0%, cost $3744.42/day (TOU energy; diesel $0), grid 13774.8 kWh/day. All parameter ranges are ASSUMED-RANGE: documented plausible bounds, NOT measured distributions - the roadload presets remain UNCALIBRATED and these bands quantify that, they do not remove it.

## Parameter ranges (all ASSUMED-RANGE)

| parameter | low | baseline | high | unit | note |
|---|---|---|---|---|---|
| mass_kg | 25000 | 32000 | 36000 | kg | EV gross mass |
| crr | 0.0048 | 0.006 | 0.0072 | - | rolling resistance; +-20% of preset |
| cd | 0.51 | 0.6 | 0.69 | - | aero drag coeff; +-15% of preset |
| drivetrain_eff | 0.85 | 0.9 | 0.95 | - | EV battery-to-wheel efficiency |
| regen_eff | 0.3 | 0.6 | 0.75 | - | regen wheel-to-battery efficiency |
| charger_eff | 0.85 | 0.9 | 0.95 | - | grid-to-battery charger efficiency |
| plug_kw | 150 | 150 | 350 | kW | depot plug power (baseline = scenario value) |
| battery_kwh | 400 | 565 | 750 | kWh | EV pack size |
| bsfc_g_per_kwh | 190 | 210 | 230 | g/kWh | diesel BSFC (diesel day ev00 only) |

## A. One-at-a-time tornado (tornado.csv, tornado_*.svg)

swing = metric(high) - metric(low), everything else at baseline. Anchor-day (ev20) rows ranked by |$/day swing|; bsfc runs on the diesel day (depot-only ev00 smart_baseline, baseline $5688.89/day) and is listed separately below the table - its swing is around a different baseline/axis and is NOT rankable against the ev20 rows (on the anchor day it is the negative control).

| parameter | day | completion swing (pp) | $/day swing | grid kWh/day swing |
|---|---|---|---|---|
| mass_kg | ev20 | +0.0 | +1493.31 | +3385.0 |
| battery_kwh | ev20 | +0.0 | -885.44 | -2369.7 |
| cd | ev20 | +0.0 | +777.97 | +1643.2 |
| crr | ev20 | +0.0 | +686.38 | +1864.1 |
| charger_eff | ev20 | +0.0 | -417.34 | -1535.3 |
| drivetrain_eff | ev20 | +0.0 | -400.71 | -1669.0 |
| plug_kw | ev20 | +0.0 | -386.01 | -0.3 |
| regen_eff | ev20 | +0.0 | -247.72 | -1472.4 |

Diesel-day row (separate axis, mirrors the SVG footnote): bsfc_g_per_kwh (ev00) completion swing +0.0 pp, $/day swing +1005.05, grid kWh/day swing +0.0 - around the ev00 baseline, not the anchor day's.

Notes observed in this run:
* Task completion never moves: every one-at-a-time excursion still completes 182/182 tasks. The depot-only day has enough slack (queueing and lateness absorb the stress instead - baseline already has 115 late arrivals).
* regen_eff is NON-MONOTONIC on $/day in this system: at 0.75 grid kWh falls to 13388 (baseline 13775) but $/day RISES to 3872 (baseline 3744) because the on-peak share of grid energy grows from 2622 to 3204 kWh - smaller/later charge needs land in pricier TOU windows. Energy and cost are not the same axis; the tornado shows both.
* plug_kw barely changes grid kWh (13774 at 350 kW vs 13775 at 150 kW - same energy, delivered faster) but cuts $/day 3744 -> 3358: total charger-queue wait drops 3659 -> 615 min and on-peak grid energy 2622 -> 1535 kWh.
* plug_kw's excursion is ONE-SIDED: its baseline sits on its low bound (150 kW is the shipped scenario value), so the lo run is identical to baseline and the quoted swing is hi-vs-baseline. It competes in the |swing| ranking against parameters swept on both sides of their baseline, which slightly understates its leverage; the same caveat applies to any parameter whose baseline sits on a bound.

## B. Probabilistic band (band.csv)

200 joint samples, stratified per parameter (latin-hypercube-lite: each parameter's marginal hits each of the 200 equal strata exactly once; strata order shuffled per parameter; single random.Random(20260725); uniform within stratum - see fleetops/uq/band.py). Uniform marginals over the ASSUMED-RANGEs, no correlations assumed.

| metric | P10 | P50 | P90 | P10-P90 spread |
|---|---|---|---|---|
| completion % | 100.0 | 100.0 | 100.0 | 0.0 |
| $/day | 2538.93 | 3290.71 | 4175.38 | 1636.45 |
| grid kWh/day | 11567.4 | 13459.0 | 15954.0 | 4386.6 |

Spearman rank correlation of each parameter with each metric (completion is constant 100% across all 200 samples, so its correlations are identically 0 and omitted):

| parameter | rho vs $/day | rho vs grid kWh/day |
|---|---|---|
| mass_kg | +0.592 | +0.665 |
| battery_kwh | -0.487 | -0.292 |
| crr | +0.310 | +0.351 |
| regen_eff | -0.286 | -0.331 |
| drivetrain_eff | -0.211 | -0.303 |
| cd | +0.188 | +0.231 |
| charger_eff | -0.079 | -0.168 |
| plug_kw | -0.077 | +0.040 |
| bsfc_g_per_kwh | -0.045 | -0.027 |

bsfc_g_per_kwh is the built-in NEGATIVE CONTROL (it cannot affect an all-EV day): its observed |rho| of 0.045 is a single draw from the null, not the noise floor itself. The analytic null standard error at n=200 is 1/sqrt(199) = 0.071, so a null |rho| up to ~0.14 (2 SE) is entirely plausible. By that standard the charger_eff (-0.079) and plug_kw (-0.077) $/day correlations are also statistically indistinguishable from zero - the one-at-a-time tornado (which shows real effects for both) is the evidence that they matter, not these rho values.

### Which parameters dominate, and what telemetry would pin them

Top 3 by |rho| on $/day (grid kWh/day agrees on the same set):

1. **mass_kg** (rho +0.59 vs $/day, +0.66 vs grid kWh/day) - pin with: per-trip gross weight from telematics/axle-load sensors or weigh-in-motion at the port gate (load varies leg to leg; the model currently uses one constant).
2. **battery_kwh** (rho -0.49 vs $/day, -0.29 vs grid kWh/day) - pin with: BMS full-charge usable-capacity estimate (and its fade trend), not the nameplate.
3. **crr** (rho +0.31 vs $/day, +0.35 vs grid kWh/day) - pin with: coast-down tests, or regression of steady-speed battery power vs speed on flat highway segments (separates rolling from aero).

Remaining parameters, cheapest data first: charger_eff and battery_kwh are already logged by any commercial EVSE/BMS pair; drivetrain_eff and regen_eff need trip-level BMS exports; cd/crr need coast-down or steady-speed regressions; bsfc_g_per_kwh (diesel day) comes off the J1939 fuel-rate channel. Full list in the table below.

| parameter | telemetry that pins it |
|---|---|
| mass_kg | per-trip gross weight from telematics/axle-load sensors or weigh-in-motion at the port gate (load varies leg to leg; the model currently uses one constant) |
| crr | coast-down tests, or regression of steady-speed battery power vs speed on flat highway segments (separates rolling from aero) |
| cd | same steady-speed power-vs-speed regression as crr (the v^2 term) or published wind-tunnel data for the actual tractor-trailer |
| drivetrain_eff | simultaneous BMS pack power vs wheel/dyno power, or per-leg kWh/mi against known duty |
| regen_eff | BMS charge-direction energy during braking events vs kinetic energy dissipated (trip logger) |
| charger_eff | charger grid-side meter kWh vs BMS pack kWh per session (both are usually already logged) |
| plug_kw | site commissioning data / EVSE nameplate + observed session power curves |
| battery_kwh | BMS full-charge usable-capacity estimate (and its fade trend), not the nameplate |
| bsfc_g_per_kwh | ECM fuel-rate channel vs engine load (J1939) or fuel purchase records vs engine-hours |

Interpretation: within these ASSUMED-RANGEs the operational answer (does the depot-only ev20 day complete?) is ROBUST - 100% completion in all 200 joint samples and every tornado excursion - while the economic answer is NOT: $/day spans $2539-$4175 (P10-P90) around a $3744 baseline, i.e. roughly -32%/+12%. Mass, pack size and rolling resistance are where telemetry buys the most certainty per sensor.

## C. FASTSim-in-the-loop leg check (leg_crosscheck.csv)

Every distinct (profile, distance) leg actually driven on the anchor day (9 legs), EV energy computed by the exact product path (ProfileLibrary.leg_energy, tiled requested trace, CLASS8_EV UNCALIBRATED preset) and by FASTSim 2.1.5 with the Demo A mirror vehicle on the same tiled cycle:

| leg profile | miles | times driven | roadload kWh | FASTSim kWh | delta % | delta % (achieved trace) | max trace miss m/s |
|---|---|---|---|---|---|---|---|
| baltimore_parcel_delivery | 32.00 | 24 | 119.50 | 83.40 | +43.28 | +41.38 | 4.67 |
| drayage_composite | 8.00 | 112 | 26.01 | 21.10 | +23.25 | +23.07 | 1.10 |
| hhddt_cruise | 20.72 | 5 | 47.45 | 45.14 | +5.11 | +5.10 | 0.21 |
| hhddt_cruise | 20.73 | 4 | 47.50 | 45.19 | +5.11 | +5.10 | 0.21 |
| hhddt_cruise | 20.74 | 32 | 47.50 | 45.19 | +5.11 | +5.10 | 0.21 |
| hhddt_cruise | 20.75 | 9 | 47.56 | 45.25 | +5.11 | +5.11 | 0.21 |
| hhddt_cruise | 21.24 | 22 | 48.95 | 46.57 | +5.12 | +5.12 | 0.21 |
| hhddt_cruise | 21.25 | 28 | 48.99 | 46.60 | +5.12 | +5.11 | 0.21 |
| hhddt_cruise | 45.00 | 18 | 99.59 | 93.79 | +6.19 | +6.18 | 0.21 |

**Median |delta| 5.12% over the 9 distinct legs; day-energy-weighted delta +16.49%** (weighting each leg by its times-driven count: roadload 12397.3 vs FASTSim 10642.4 kWh over the driven day). The two are not the same number because the day drives the worst-matched legs the most - 46.6% of the day's roadload kWh rides on legs with |delta| > 20% - so the distinct-leg median understates the day-level model divergence; quote the weighted figure for day-scale energy/cost questions. Max |delta| 43.28% (on baltimore_parcel_delivery 32 mi). The achieved-trace deltas are within ~2 points of the requested-trace deltas on every leg, so trace-following is not the driver; the gap is the documented Demo A model-philosophy differences (regen credit, mapped vs constant efficiencies, air density, rotating mass, integration scheme), which are largest on stop-heavy cycles. Direction is one-signed: roadload reads HIGHER (more conservative) on every leg, consistent with Demo A. The drayage_composite +23% sits on top of the documented head-of-cycle composition bias (fleetops/profiles.py): both models see the same queue/creep-heavy 8-mi head; the delta between them is the model gap, not the tiling.

## Files

* tornado.csv, tornado_completion_pct.svg, tornado_cost_usd_day.svg, tornado_grid_kwh_day.svg (task A)
* band.csv (task B)
* leg_crosscheck.csv (task C)
* harness.py / tornado.py / band.py / crosscheck_fastsim.py / run_all.py - the code; tests in tests/test_uq.py
