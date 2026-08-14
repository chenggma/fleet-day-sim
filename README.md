# fleet-day-sim

[![tests](https://github.com/chenggma/fleet-day-sim/actions/workflows/tests.yml/badge.svg)](https://github.com/chenggma/fleet-day-sim/actions/workflows/tests.yml)

A discrete-event simulator for one working day of a drayage fleet — routes,
state of charge, charger queues, time-of-use billing — with the uncertainty
analysis that says how much of its output you should believe.

Standard library only. 87 tests. The interesting results are the ones about
the model's own reliability.

Scenario: 20 Class-8 trucks working the I-710 port corridor in Los Angeles,
with leg durations taken from measured Caltrans corridor travel times and
drive cycles from NREL FleetDNA. Energy comes from a road-load physics model
(`roadload/`), electricity is priced on Southern California Edison's
**TOU-EV-9** rates transcribed from the CPUC-filed schedule (Advice 5829-E,
effective 2026-06-01) with a page citation on every value.

The scenario is **REPRESENTATIVE** — assembled from public sources, not a
customer's fleet — and the energy presets are **UNCALIBRATED**. Everything
below is written so those two facts stay visible in the results rather than
in a footnote.

---

## 1. The cost is uncertain; the service level is not

![Parameter band](figures/fig2_parameter_band.png)

200 joint draws across every assumed parameter range at once
(Latin-hypercube-lite, seed 20260725, uniform marginals).

Cost spans **$2,539 to $4,175 per day** between the 10th and 90th
percentiles — a 60% swing, on a day whose anchor estimate is $3,744. Grid
energy spans 11,567 to 15,954 kWh.

Task completion is **100% in all 200 draws**. Not "high" — invariant. The
depot-only day has enough slack that parameter stress is absorbed by
queueing and lateness instead of by failing work; the anchor day already
carries 115 late arrivals. That is a finding about where this scenario's
margin actually sits, and it means completion is useless as a discriminator
here while cost is highly sensitive.

## 2. Mass dominates, and energy and cost are not the same axis

![Cost tornado](figures/fig1_cost_tornado.png)

One parameter at a time across its assumed range, everything else at anchor.
Vehicle mass alone moves the day by $1,493. Two results worth more than the
ranking:

**`regen_eff` is non-monotonic in cost.** Raising regeneration efficiency to
0.75 *lowers* grid energy (13,775 → 13,388 kWh) and *raises* cost
(\$3,744 → \$3,872), because a smaller, later charging need lands in more
expensive time-of-use windows: on-peak energy grows from 2,622 to 3,204 kWh.
Any analysis that treats kWh as a proxy for dollars gets the sign wrong here.

**`plug_kw`'s excursion is one-sided** — its anchor value sits on its own
lower bound, so its quoted swing is high-versus-anchor while every other
parameter is swept both ways. That understates its leverage, and it is
flagged rather than quietly ranked. Faster plugs barely change energy
(13,774 vs 13,775 kWh — same energy, delivered sooner) but cut cost
\$3,744 → \$3,358, by dropping total queue wait from 3,659 to 615 minutes.

The band analysis carries a **built-in negative control**: diesel BSFC,
which cannot affect an all-electric day. Its observed rank correlation with
cost is −0.045. The analytic null standard error at n=200 is 0.071, so
anything under about |0.14| is indistinguishable from zero — which also
disqualifies the `charger_eff` and `plug_kw` correlations, even though the
one-at-a-time runs show both genuinely matter. The two methods disagree, and
the report says which one to believe and why.

## 3. The energy model was checked against an independent one, and it reads high

![FASTSim crosscheck](figures/fig3_fastsim_crosscheck.png)

Every leg actually driven on the anchor day, re-run through **NREL FASTSim
2.1.5** with the same tiled drive cycle and the same Class-8 EV recipe.

The road-load model reads **high on all 9 legs** — median +5.1%, worst
+43.3% on the stop-heavy parcel cycle. The bias is one-signed and largest
where braking is most frequent, which points at the known discretisation
choice: per-step power is evaluated at end-of-step speed with
backward-difference acceleration, matching a per-second `(v, dv_dt)` kernel
interface, and that undercounts regeneration on steps that brake to a stop.

Consequence, stated plainly: every energy and cost number this repository
produces reads high by roughly that much, and more for stop-heavy duty
cycles. The correction is not applied silently anywhere.

## 4. The electrification sweep

![Electrification sweep](figures/fig4_electrification_sweep.png)

Cost and service against the share of the fleet electrified, for depot-only
charging and for depot plus the real public DCFC sites in the area (45
California medium/heavy-duty public DC fast chargers, from the AFDC station
inventory).

---

## Run it

```bash
python3 -m unittest discover -s tests            # 87 tests, ~1 s
```

```bash
python3 -m fleetops.make_representative          # rebuild the scenario (seed 42)
python3 -m fleetops.run_day --chargers depot_only --ev 0    # diesel status quo
python3 -m fleetops.run_day --chargers afdc --ev 20         # all-electric
python3 -m fleetops.sweep_electrification        # the 0-100% EV curve
python3 -m fleetops.sweep_sites                  # marginal value per charger site
python3 -m fleetops.uq.run_all                   # tornado + 200-sample band
```

```bash
pip install matplotlib && python3 figures/make_figures.py
```

The engine is RNG-free and the sampler is seeded, so reruns are
byte-identical. Regenerating the figures also writes
`figures/figure_facts.json`, which is where the percentiles and crosscheck
numbers quoted above come from — they cannot drift from the figures.

The FASTSim crosscheck is the one thing that needs a third-party package
(`pip install fastsim==2.1.5`); its output is committed, so the figure
regenerates without it.

## What is in here

| path | what it is |
|---|---|
| `fleetops/engine.py` | the discrete-event core: SOC tracking, FIFO charger queues, task completion, lateness |
| `fleetops/tariff.py` | TOU energy and demand charges, one billing interval per session |
| `fleetops/uq/` | tornado sensitivity, the 200-sample band, the FASTSim crosscheck |
| `fleetops/data/` | the tariff schedule, EIA diesel prices, AFDC charger inventory, with provenance |
| `roadload/` | the road-load energy model — Class-8 diesel and BEV with regen, plus cars |
| `demos/demo_b_fleetdna/` | NREL FleetDNA duty cycles, normalised into the drive cycles the scenario uses |
| `demos/demo_a_fastsim/` | the original FASTSim benchmark that the leg crosscheck extends |
| `fleetops/uq/UQ.md` | the full uncertainty write-up, including everything summarised above |

`demos/demo_c_pems/results/` holds corridor travel times used as an input.
They are produced by a separate repository — the corridor twin — from
official Caltrans sensor data; only the results travel here, so this
repository has no PeMS dependency.

`roadload/` is shared with that repository. It is duplicated rather than
packaged so that either repository runs on its own from a clean checkout.

## What this does not claim

- **The scenario is representative, not real.** 20 trucks, 182–188 tasks,
  assembled from public duty cycles and public corridor times. No customer
  data was used, and none is present.
- **The energy presets are uncalibrated,** and read high against FASTSim by
  the amounts in finding 3. The bands in finding 1 quantify that
  uncertainty; they do not remove it.
- **Every parameter range is ASSUMED-RANGE** — documented plausible bounds,
  not measured distributions. A percentile from a uniform guess is still a
  guess with a percentile on it.
- **Tariff values are transcribed, not modelled,** with per-value page
  citations in `fleetops/data/tariff_sce_tou_ev_9.json` — and the
  simplifications made in transcription are listed in the same file.
- **One day, one depot, one region.** No seasonal variation, no multi-day
  state, no battery degradation.

## Data and licence

Code is MIT (`LICENSE`). Third-party data keeps its own terms — **[DATA.md](DATA.md)**
has the source-by-source breakdown, including the two SCE tariff PDFs this
repository deliberately does not redistribute and what ships in their place.
