# Demo B results: roadload model on real heavy-duty duty cycles

All numbers in this file were produced by `run_real_cycles.py` in this session from the normalized cycles in `data/normalized/` (provenance: `data/PROVENANCE.md`). Vehicle parameters are the roadload package presets `CLASS8_DIESEL` and `CLASS8_EV` — **UNCALIBRATED typical values (assumed parameters), not validated against fleet data**. Cycles carry no grade data, so grade is 0 throughout (assumed).

Definitions: *stop* = transition below 0.1 m/s; *mean speed* includes idle time; *regen share* = regen kWh recovered to the battery divided by positive tractive (wheel) energy; *accel/aero kWh/mi* = per-mile positive inertial and aerodynamic wheel energy computed with CLASS8_EV parameters (mass 32,000 kg, cd 0.60, A 10 m^2, rho 1.225) — a kinetic-intensity-style duty-cycle descriptor; their ratio is listed as accel/aero. The CSV adds `stopped_s` (seconds at <= 0.1 m/s) and `diesel_idle_fuel_share` (stopped seconds x 0.88 g/s idle rate divided by total fuel). NOTE: Demo C's `ev_regen_share` uses a DIFFERENT denominator (regen / gross battery draw incl. aux and drivetrain losses); the two demos' regen-share columns are not directly comparable.

## Per-cycle table

| cycle | source | mi | mean mph | stops/mi | diesel mpg | EV kWh/mi | regen kWh | regen share | min SOC | accel kWh/mi | aero kWh/mi | accel/aero |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| hhddt_cruise | NLR DriveCAT 013 (CARB/WVU HHDDT cruise segment) | 23.07 | 39.9 | 0.26 | 5.99 | 2.19 | 2.53 | 5.6% | 0.811 | 0.64 | 0.92 | 0.69 |
| hhddt_composite | NLR DriveCAT 015 (CARB/WVU HHDDT 4-mode composite) | 26.05 | 26.0 | 0.50 | 5.34 | 2.29 | 5.65 | 10.4% | 0.795 | 0.82 | 0.84 | 0.98 |
| drayage_composite | NLR DriveCAT 007 (POLA/POLB 4-mode drayage composite) | 35.21 | 17.6 | 0.77 | 4.16 | 2.63 | 18.25 | 20.1% | 0.736 | 1.43 | 0.76 | 1.87 |
| hhddt_transient | NLR DriveCAT 014 (CARB/WVU HHDDT transient segment) | 2.85 | 15.3 | 1.40 | 3.63 | 2.69 | 3.08 | 34.8% | 0.885 | 2.34 | 0.29 | 8.14 |
| cfr1037_transient | 40 CFR 1037 App. A via eCFR API (EPA HD transient) | 2.84 | 15.3 | 1.76 | 3.59 | 2.74 | 3.09 | 34.5% | 0.884 | 2.39 | 0.29 | 8.30 |
| baltimore_parcel_delivery | NLR DriveCAT 002 (Baltimore parcel delivery) | 20.46 | 19.1 | 1.91 | 2.69 | 3.68 | 32.60 | 35.3% | 0.766 | 3.69 | 0.46 | 7.95 |
| udds_hd_drivecat | NLR DriveCAT 016 (EPA HD-UDDS) | 5.55 | 18.8 | 2.52 | 3.50 | 2.94 | 5.39 | 29.6% | 0.871 | 2.16 | 0.59 | 3.65 |
| udds_hd_epa | EPA huddscol.txt (HD-UDDS) | 5.55 | 18.8 | 2.52 | 3.50 | 2.94 | 5.39 | 29.6% | 0.871 | 2.16 | 0.59 | 3.65 |
| drayage_creep_queue | NLR DriveCAT 003 (POLA/POLB drayage creep/queue) | 0.26 | 0.7 | 23.33 | 0.65 | 8.98 | 0.15 | 27.9% | 0.896 | 1.66 | 0.02 | 100.65 |
| hhddt_creep | NLR DriveCAT 012 (CARB/WVU HHDDT creep segment) | 0.12 | 1.8 | 24.14 | 1.57 | 4.41 | 0.04 | 18.5% | 0.899 | 1.16 | 0.01 | 166.81 |

## The money analysis: stop intensity vs energy penalty

Cycles ranked by stops per mile. The *penalty* columns normalize each cycle's per-mile energy to the least stop-intense cycle (`hhddt_cruise`, 0.26 stops/mi, 5.99 mpg diesel, 2.19 kWh/mi EV).

| cycle | stops/mi | diesel gal/mi | diesel penalty | EV kWh/mi | EV penalty | diesel penalty / EV penalty |
|---|---|---|---|---|---|---|
| hhddt_cruise | 0.26 | 0.1670 | 1.00x | 2.19 | 1.00x | 1.00 |
| hhddt_composite | 0.50 | 0.1874 | 1.12x | 2.29 | 1.04x | 1.07 |
| drayage_composite | 0.77 | 0.2404 | 1.44x | 2.63 | 1.20x | 1.20 |
| hhddt_transient | 1.40 | 0.2752 | 1.65x | 2.69 | 1.23x | 1.34 |
| cfr1037_transient | 1.76 | 0.2786 | 1.67x | 2.74 | 1.25x | 1.33 |
| baltimore_parcel_delivery | 1.91 | 0.3720 | 2.23x | 3.68 | 1.68x | 1.32 |
| udds_hd_drivecat | 2.52 | 0.2854 | 1.71x | 2.94 | 1.35x | 1.27 |
| udds_hd_epa | 2.52 | 0.2854 | 1.71x | 2.94 | 1.35x | 1.27 |
| drayage_creep_queue | 23.33 | 1.5356 | 9.20x | 8.98 | 4.10x | 2.24 |
| hhddt_creep | 24.14 | 0.6360 | 3.81x | 4.41 | 2.02x | 1.89 |

**Reading it off the real data.** Going from `hhddt_cruise` (0.26 stops/mi) to the most stop-intense cycle, `hhddt_creep` (24.14 stops/mi), diesel fuel per mile rises 3.8x while EV energy per mile rises 2.0x; on the worst-penalty cycle, `drayage_creep_queue` (23.33 stops/mi), diesel degrades 9.2x vs 4.1x for the EV. The real cycles do show the story: the diesel penalty grows roughly twice as fast as the EV penalty at the stop-intense end (diesel/EV penalty ratio 2.24 on `drayage_creep_queue`, 1.89 on `hhddt_creep`).

**Two mechanisms, honestly separated.** (1) *Regen*: on the stop-and-go working cycles the EV recovers a large share of tractive energy that the diesel brakes away — `udds_hd_drivecat` (2.52 stops/mi) recovers 5.4 kWh, 30% of positive tractive energy, and its diesel/EV penalty ratio is 1.27; the highway baseline `hhddt_cruise` recovers only 6%. (2) *Idle fuel*: on the near-stationary creep cycles most of the diesel penalty is idle burn over almost no distance — stopped time at 0.88 g/s accounts for 81% of total fuel on `drayage_creep_queue` and 38% on `hhddt_creep` (vs 1% on `hhddt_cruise`), while the EV pays only its 5 kW aux load when stopped. Both mechanisms favor the EV, and both come straight from the model physics applied to these real traces.

Monotonicity check (honest): across the 10 cycles ranked by stops/mi, the diesel-penalty/EV-penalty ratio has 4 rank inversion(s) — see the table above; stop count is not the only driver (mean speed and accel intensity also matter), but the overall trend is as stated.

## Charts

![stop_intensity_penalty.png](stop_intensity_penalty.png)

![regen_share.png](regen_share.png)

## Caveats

- CLASS8_DIESEL / CLASS8_EV presets are uncalibrated typical values (assumed); nothing here is validated against fleet measurements.
- All cycles are speed-only; zero grade assumed throughout.
- Constant drivetrain efficiency and constant BSFC in the model understate real diesel part-load penalties; the diesel degradation shown is therefore, if anything, conservative in structure — but do not quote these as measured vehicle numbers.
- `udds_hd_epa` and `udds_hd_drivecat` are the same trace from two hosts (byte-identical after normalization) and duplicate each other in the tables; `cfr1037_transient` and `hhddt_transient` are related but distinct tabulations.
- The two creep cycles cover very short distances (0.12 and 0.26 mi), so their per-mile figures are extreme but arithmetically exact for the trace.
