# fleetops — discrete-event fleet-day simulator

Stdlib-only (Python 3.9) discrete-event day simulator that turns a fleet
spec + schedules + charger sites + a TOU tariff into per-truck timelines,
completion/lateness, energy, cost breakdown, and queue statistics.
Energy per driven leg comes from the existing `roadload` model over the
Demo B real drive cycles. This layer is a fleet-operations interface, not a traffic
microsimulator.

**Calibration status (read first):** the roadload presets are
UNCALIBRATED. The shipped scenario is REPRESENTATIVE, not customer data.
SCE TOU-EV-9 $/kWh values are REAL-TRANSCRIBED from the CPUC-filed
schedule PDF (Sheet 91208-E, effective 2026-06-01, below-2kV bundled;
see `data/tariff_sce_tou_ev_9.json` for the per-value page citations
and the stated simplifications). The diesel price is REAL-EIA (CA
on-highway weekly retail, `data/diesel_price_ca_eia.json`, with a
documented fallback to the old ASSUMED $5.00/gal if that file is
absent). Remaining assumed parameters are labeled ASSUMED in the config
and outputs; every output prints its provenance labels.

## Quick start

```bash
cd fleet-day-sim
python3 -m fleetops.make_representative        # regenerate scenario (seed 42)
python3 -m fleetops.run_day --chargers depot_only --ev 0    # diesel status quo
python3 -m fleetops.run_day --chargers afdc --ev 20         # 100% EV + real AFDC sites
python3 -m fleetops.run_day --chargers depot_only --ev 20 --policy smart_baseline
python3 -m fleetops.sweep_electrification      # 0..100% EV curve (CSV + SVG)
python3 -m fleetops.sweep_electrification --policy smart_baseline
python3 -m fleetops.sweep_sites                # marginal value per charger site
python3 -m fleetops.compare_policies           # naive vs smart bracket table
python3 -m unittest tests.test_fleetops        # from the repo root
```

Outputs land in `fleetops/results/`.

## Package layout

| module | role |
|---|---|
| `schemas.py` | JSON input specs + loaders (schemas documented in the module docstring) |
| `profiles.py` | Demo B normalized cycles as the speed-profile library; leg-energy method |
| `tariff.py` | TOU tariff engine (SCE TOU-EV-style; windows must tile 24 h) |
| `engine.py` | discrete-event fleet-day simulation (heapq event loop, FIFO charger queues) |
| `report.py` | timeline CSV, summary lines with mandatory caveats, SVG chart |
| `make_representative.py` | seeded generator for the REPRESENTATIVE scenario |
| `run_day.py` | run one day, write timeline + summary |
| `sweep_electrification.py` | 0..100% electrified → cost & completion curve + chart |
| `sweep_sites.py` | marginal completion/cost delta per candidate charger site |
| `compare_policies.py` | naive vs smart bracket table over the three scenarios |

## Inputs (JSON, documented in `schemas.py`)

`fleet.json` (trucks: id, powertrain diesel|ev, battery_kwh, depot),
`schedule.json` (ordered tasks: origin, dest, earliest_start,
latest_end, service_min), `legs.json` (per origin–dest and departure
hour: distance_mi, duration_min, speed-profile ref; `"*"` fallback),
`chargers_*.json` (site id, location label, n_plugs, kw_per_plug),
`data/tariff_sce_tou_ev_9.json` (TOU windows + demand $/kW).

## Methods that need stating

- **Leg energy:** the mapped 1 Hz cycle is tiled end-to-end until its
  cumulative distance reaches the leg's `distance_mi`, truncated at the
  first second the target is met, then run through `roadload.simulate`
  (CLASS8_EV / CLASS8_DIESEL). Distance overshoot < one second of travel.
  **Head-of-cycle composition bias (measured):** a leg shorter than the
  cycle's native distance uses only the head of the cycle, whose
  composition differs from the whole — `drayage_composite` (native
  35.21 mi, 2.627 kWh/mi full-cycle, CLASS8_EV) gives 3.249 kWh/mi
  truncated to 8 mi (+23.7%) and 3.164 kWh/mi at 16 mi (+20.5%). The
  8-mi DEPOT↔PORT legs sit in this regime: their kWh/mi is
  systematically above the full-cycle average because the head of the
  drayage cycle is queue/creep-heavy. Documented modeling choice; it
  disappears once measured per-leg traces replace tiled cycles.
  The *timeline* uses `duration_min` from `legs.json` (measured Demo C
  times for I-710), which may differ from the tiled-cycle duration; the
  cycle exists to give roadload a second-by-second speed trace.
- **Profile mapping:** port/drayage legs → `drayage_composite`, delivery
  legs → `baltimore_parcel_delivery`, highway/I-710 legs →
  `hhddt_cruise` (all real Demo B cycles).
- **I-710 legs:** travel time by departure hour from
  `demos/demo_c_pems/results/corridor_energy.csv` (official Caltrans
  PeMS D7, June 2–4 2026), averaged per hour and direction.
- **Charging:** battery-side power = min(plug kW, 350 kW pack limit);
  grid = battery / 0.90 (efficiency ASSUMED); charge when a leg would
  land below the 15% reserve, up to the 90% target (both ASSUMED);
  FIFO queue per site, plug capacity enforced; overnight top-up at the
  depot. An EV that cannot make its next leg and has no charger present
  aborts remaining tasks and deadheads to its depot if reachable, else
  it is stranded. **The reserve is soft**: if no charger is present but
  the leg is feasible (SOC stays ≥ 0), the truck proceeds below the
  reserve and the drive row's status carries a `_below_reserve` suffix
  (e.g. the shipped AFDC timeline has T05/T19/T20 landing at 14.9%).
- **Dispatch (charge_policy):** two policies bracket the result space;
  the per-run on-peak share and policy are printed in every summary's
  DISPATCH CAVEAT, and the EV-side cost reflects the dispatch choice,
  not physics.
  - `naive_greedy` (default; legacy alias `greedy`) — the
    intentionally-simple baseline an optimizer should beat: charge
    immediately when the next leg would land below the 15% reserve,
    only at the current location, no TOU awareness. 36.5% of grid kWh
    lands on-peak in the depot-only 20-EV day. All previously published
    numbers used this policy and remain reproducible (unsuffixed result
    filenames).
  - `smart_baseline` — a deterministic rule-based **HEURISTIC
    BASELINE** (its role is bracketing [naive, smart], NOT optimality):
    (a) opportunity charging during task gaps/depot dwells when SOC <
    80%, a plug is free, and the start is off-peak, sized to fit the
    gap; (b) TOU awareness: the overnight top-up (unbounded slack) is
    shifted to the earliest start whose whole interval avoids the
    on-peak window — required mid-day charges have no slack in the
    shipped schedules and start immediately; (c) strict 20% reserve:
    a leg chain predicted (leg-energy table) to land below reserve
    before the next directly-chargeable location triggers a charge stop
    first, at the on-site charger or via a detour to the nearest
    two-way-reachable site (`detour_to_charge`/`detour_return` rows).
    The lookahead prices every leg at its predicted departure hour
    (advancing by leg duration + service and clamping to each task's
    earliest_start, so hour-dependent legs after a long wait are priced
    at the hour they actually run). The reserve is a best-effort
    PREDICTION, not a hard guarantee: if even a full pack cannot keep
    the chain above reserve, or no charger site is reachable along the
    chain, the truck proceeds on feasible legs and rows carry
    `_below_reserve` markers (after the inserted charge stop whenever
    one was possible). Result files carry a `_smart_baseline` suffix.
- **Horizon:** the day is simulated to a hard stop at 48 h. A charge cut
  by the horizon is billed only up to the horizon with pro-rata SOC
  credited, and affected trucks are flagged `incomplete_at_horizon`
  with explicit `*_at_horizon` timeline rows (never a silent "ok").
- **Lateness:** a task is late iff arrival at `dest` > `latest_end`.
- **Costs:** charging intervals are split exactly at TOU boundaries;
  demand charge = tariff $/kW × per-site max concurrent grid kW
  (genuinely $0.00 on TOU-EV-9 — REAL-TRANSCRIBED from the schedule
  PDF pp.1-2: no demand charge since 2019-03-01, CPUC phase-in
  pending). Diesel dollars use the REAL-EIA CA on-highway weekly
  retail price from `data/diesel_price_ca_eia.json` (fallback: ASSUMED
  $5.00/gal if the file is absent). Sweep "cost proxy/day" = TOU
  energy + demand/21 workdays (ASSUMED) + diesel.
- **Determinism:** the engine has no RNG (heapq with a sequence-number
  tie-breaker); the scenario generator uses one seeded
  `random.Random`. Same seed → byte-identical outputs (tested).

## Charger data reality

Default scenario is **depot-only** charging — the realistic drayage
status quo. The `afdc` scenario adds four real public MD/HD-capable
DC-fast stations (WattEV Port of Long Beach Pier A ×26, WattEV Gardena
×12, WattEV Vernon ×5, Tom's Truck Center Santa Fe Springs ×14) from
the USDOT/BTS mirror of the AFDC database — existence and plug counts
real, per-plug kW ASSUMED (the AFDC schema has no kW field), mapping of
street addresses to scenario nodes a documented modeling judgment. See
`data/PROVENANCE.md` for URLs, hashes, and the recorded dead ends
(developer.nrel.gov DNS dead; afdc.energy.gov bulk download is
form-gated; library.sce.com still dead 2026-07-25 — its CloudFront
CNAME has no A record — but the tariff book now lives on SCE's public
SharePoint, which is where the TOU-EV-9 schedule PDF was fetched).

## Policy bracket: naive vs smart (REPRESENTATIVE seed-42 day)

Generated by `python3 -m fleetops.compare_policies`
(`results/policy_bracket.csv`), rerun 2026-07-25 with the transcribed
tariff and EIA diesel price. REPRESENTATIVE scenario, roadload presets
UNCALIBRATED, tariff energy values REAL-TRANSCRIBED (SCE TOU-EV-9,
Sheet 91208-E, eff 2026-06-01, below-2kV bundled), diesel REAL-EIA
$6.471/gal (CA on-highway, week of 2026-07-20); cost proxy/day = TOU
energy + demand/21 workdays (ASSUMED) + diesel.

| scenario | policy | completion | strand/abort | late | on-peak share | $/day proxy |
|---|---|---|---|---|---|---|
| diesel ev00 | naive_greedy | 100.0% (182/182) | 0 | 0 | — (no charging) | $5,688.89 |
| diesel ev00 | smart_baseline | 100.0% (182/182) | 0 | 0 | — (no charging) | $5,688.89 |
| depot-only ev20 | naive_greedy | 85.7% (156/182) | **12 of 20** | 0 | 36.5% | $1,549.19 |
| depot-only ev20 | smart_baseline | **100.0% (182/182)** | **0** | 115 | 19.0% | $3,744.42 |
| afdc ev20 | naive_greedy | 100.0% (182/182) | 0 | 41 | 13.1% | $2,933.31 |
| afdc ev20 | smart_baseline | 100.0% (182/182) | 0 | 53 | 0.4% | $2,406.27 |

Reading the bracket honestly: the naive depot-only $/day is *lower*
only because 12 trucks quit early and 26 tasks never ran (energy for
undriven miles is never bought); the smart depot-only day buys ~3×
the grid energy to finish all 182 tasks, at the cost of 115 late
tasks and long queues at the 4×150 kW depot plugs (mid-day detour
charging). On the AFDC day the smart policy is strictly cheaper (49.6
of 11,693.7 grid kWh on-peak, 0.4%) but trades 12 more late tasks for
the stricter 20% reserve. The 12/20 strand-or-abort and 36% on-peak of the naive
depot-only day are policy artifacts of the intentionally-simple
baseline, not physics — that is exactly what the bracket is for.

## Tests

`tests/test_fleetops.py`: energy conservation (per-truck SOC closure and
leg-sum identity, both policies incl. detour legs), queue invariants
(plug capacity, FIFO order), lateness boundary cases, tariff math
against a hand-computed example (embedded in the test), midnight wrap,
determinism (byte-identical outputs for the same seed, both policies),
smoke runs of both sweeps, and the policy bracket on the shipped
scenario (completion(smart) >= completion(naive), on-peak share(smart)
< on-peak share(naive), TOU-shifted overnight charge, opportunity
charging in task gaps). The strict-reserve mechanism is tested three
ways: a synthetic day that forces a below-reserve leg asserts the
inserted charge stop is the row immediately before the offending leg;
the shipped smart depot-only day's fleet-minimum SOC is pinned at >=
the 20% reserve (the shipped day has no below-reserve smart rows, so
this is the binding assertion); and the chain lookahead is
regression-tested to price hour-dependent legs at each task's
earliest_start hour, not the wait's start hour. Run with the existing
suite: `python3 -m unittest discover tests`.
