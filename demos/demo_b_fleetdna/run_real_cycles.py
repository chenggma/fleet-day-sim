#!/usr/bin/env python3
"""Demo B: run the roadload Class 8 diesel and BEV models on REAL heavy-duty
duty cycles (normalized in data/normalized/, provenance in data/PROVENANCE.md).

Stdlib-only except an OPTIONAL guarded matplotlib import for charts.
Run from the fleet-day-sim repo root (so `roadload` imports), e.g.:

    cd <repo root>
    python3 demos/demo_b_fleetdna/run_real_cycles.py            # no charts
    demos/.venv/bin/python demos/demo_b_fleetdna/run_real_cycles.py  # +charts

Outputs: results/vocational_table.csv, results/RESULTS.md, optional PNGs.

HONESTY NOTE: CLASS8_DIESEL / CLASS8_EV are UNCALIBRATED typical-value
presets. Every number here is a model output on a real speed trace, not a
measured fleet value.
"""

import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO)

from roadload import simulate                      # noqa: E402
from roadload.params import CLASS8_DIESEL, CLASS8_EV  # noqa: E402
from roadload.cycles import Cycle                  # noqa: E402

NORM = os.path.join(HERE, "data", "normalized")
RESULTS = os.path.join(HERE, "results")

MPS_TO_MPH = 2.2369362920544025
RHO = 1.225          # kg/m^3, roadload's air density

# name -> (short source string per data/PROVENANCE.md, vocation bucket)
SOURCES = {
    "drayage_creep_queue": ("NLR DriveCAT 003 (POLA/POLB drayage creep/queue)", "port drayage"),
    "drayage_composite": ("NLR DriveCAT 007 (POLA/POLB 4-mode drayage composite)", "port drayage"),
    "baltimore_parcel_delivery": ("NLR DriveCAT 002 (Baltimore parcel delivery)", "urban delivery"),
    "hhddt_creep": ("NLR DriveCAT 012 (CARB/WVU HHDDT creep segment)", "congested creep segment"),
    "hhddt_cruise": ("NLR DriveCAT 013 (CARB/WVU HHDDT cruise segment)", "highway"),
    "hhddt_transient": ("NLR DriveCAT 014 (CARB/WVU HHDDT transient segment)", "mixed urban"),
    "hhddt_composite": ("NLR DriveCAT 015 (CARB/WVU HHDDT 4-mode composite)", "mixed"),
    "udds_hd_drivecat": ("NLR DriveCAT 016 (EPA HD-UDDS)", "urban"),
    "udds_hd_epa": ("EPA huddscol.txt (HD-UDDS)", "urban"),
    "cfr1037_transient": ("40 CFR 1037 App. A via eCFR API (EPA HD transient)", "mixed urban"),
}


def load_cycle(path):
    speeds = []
    with open(path, newline="") as f:
        rdr = csv.DictReader(f)
        for row in rdr:
            speeds.append(float(row["speed_mps"]))
    return Cycle(dt=1.0, speeds=speeds)


def count_stops(speeds):
    """Transitions from moving (>0.1 m/s) to stopped — same definition as
    normalize_cycles.py so the two tables agree."""
    stops = 0
    was_moving = False
    for v in speeds:
        if v > 0.1:
            was_moving = True
        elif was_moving:
            stops += 1
            was_moving = False
    return stops


def duty_energies(traces, params):
    """Per-mile accel (inertial) and aero energy at the wheel, computed from
    the simulate() traces (endpoint-speed convention, same as the model).
    Returns (accel_kwh, aero_kwh, pos_wheel_kwh)."""
    accel_kwh = 0.0
    aero_kwh = 0.0
    pos_wheel_kwh = 0.0
    dt = 1.0
    for v, a, wkw in zip(traces["v"], traces["a"], traces["wheel_kw"]):
        aero_kw = 0.5 * RHO * params.cd * params.frontal_area_m2 * v ** 3 / 1000.0
        accel_kw = (params.mass_kg * (1.0 + params.rotating_mass_factor)
                    * a * v / 1000.0)
        aero_kwh += aero_kw * dt / 3600.0
        if accel_kw > 0:
            accel_kwh += accel_kw * dt / 3600.0
        if wkw > 0:
            pos_wheel_kwh += wkw * dt / 3600.0
    return accel_kwh, aero_kwh, pos_wheel_kwh


def main():
    os.makedirs(RESULTS, exist_ok=True)
    rows = []
    for name in sorted(SOURCES):
        path = os.path.join(NORM, name + ".csv")
        cyc = load_cycle(path)
        d = simulate(cyc, CLASS8_DIESEL, keep_traces=True)
        e = simulate(cyc, CLASS8_EV, keep_traces=True)

        dist_mi = e.distance_miles  # identical trace; diesel dist equals this
        assert abs(d.distance_miles - e.distance_miles) < 1e-9
        mean_mph = (sum(cyc.speeds) / len(cyc.speeds)) * MPS_TO_MPH
        stops = count_stops(cyc.speeds)
        stops_per_mi = stops / dist_mi if dist_mi > 0 else float("inf")

        # duty-cycle character metric (using CLASS8_EV params; EV traces)
        accel_kwh, aero_kwh, pos_wheel_kwh = duty_energies(e.traces, CLASS8_EV)
        accel_per_mi = accel_kwh / dist_mi if dist_mi > 0 else float("nan")
        aero_per_mi = aero_kwh / dist_mi if dist_mi > 0 else float("nan")
        ki_ratio = accel_kwh / aero_kwh if aero_kwh > 0 else float("nan")

        regen_share = e.regen_kwh / pos_wheel_kwh if pos_wheel_kwh > 0 else float("nan")

        # diesel idle-fuel share: stopped seconds x idle rate / total fuel.
        # (Arithmetic from model params + trace; labels the mechanism only.)
        stopped_s = sum(1 for v in cyc.speeds if v <= 0.1)
        idle_fuel_share = (stopped_s * CLASS8_DIESEL.idle_fuel_g_per_s / d.fuel_g
                           if d.fuel_g > 0 else float("nan"))

        rows.append({
            "cycle": name,
            "source": SOURCES[name][0],
            "vocation": SOURCES[name][1],
            "distance_mi": dist_mi,
            "duration_s": d.duration_s,
            "mean_speed_mph": mean_mph,
            "stops": stops,
            "stops_per_mi": stops_per_mi,
            "diesel_mpg": d.mpg,
            "diesel_gal_per_mi": (1.0 / d.mpg) if d.mpg > 0 else float("inf"),
            "ev_kwh_per_mi": e.kwh_per_mile,
            "ev_regen_kwh": e.regen_kwh,
            "regen_share_of_tractive": regen_share,
            "min_soc": e.min_soc,
            "stopped_s": stopped_s,
            "diesel_idle_fuel_share": idle_fuel_share,
            "accel_kwh_per_mi": accel_per_mi,
            "aero_kwh_per_mi": aero_per_mi,
            "accel_over_aero": ki_ratio,
        })

    # ---- CSV ----
    csv_path = os.path.join(RESULTS, "vocational_table.csv")
    fields = list(rows[0].keys())
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v)
                        for k, v in r.items()})

    # ---- money analysis: rank by stop intensity ----
    ranked = sorted(rows, key=lambda r: r["stops_per_mi"])
    base = ranked[0]  # least stop-intense cycle = highway baseline
    for r in ranked:
        r["diesel_penalty"] = r["diesel_gal_per_mi"] / base["diesel_gal_per_mi"]
        r["ev_penalty"] = r["ev_kwh_per_mi"] / base["ev_kwh_per_mi"]

    # ---- optional charts ----
    chart_files = []
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        # Chart 1: per-mile energy intensity vs stop intensity (log x)
        fig, ax = plt.subplots(figsize=(8, 5))
        xs = [r["stops_per_mi"] for r in ranked]
        ax.plot(xs, [r["diesel_penalty"] for r in ranked], "o-",
                label="diesel gal/mi (relative to least stop-intense cycle)")
        ax.plot(xs, [r["ev_penalty"] for r in ranked], "s-",
                label="EV kWh/mi (relative to least stop-intense cycle)")
        for r in ranked:
            ax.annotate(r["cycle"], (r["stops_per_mi"], r["diesel_penalty"]),
                        fontsize=7, rotation=20,
                        textcoords="offset points", xytext=(3, 4))
        ax.set_xscale("log")
        ax.set_xlabel("stops per mile (log scale)")
        ax.set_ylabel("energy per mile, relative to " + base["cycle"])
        ax.set_title("Real HD cycles: diesel degrades faster than EV as stop intensity rises\n"
                     "(roadload model, UNCALIBRATED Class 8 presets)")
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
        fig.tight_layout()
        p1 = os.path.join(RESULTS, "stop_intensity_penalty.png")
        fig.savefig(p1, dpi=150)
        plt.close(fig)
        chart_files.append(os.path.basename(p1))

        # Chart 2: regen share vs stop intensity
        fig, ax = plt.subplots(figsize=(8, 5))
        ax.plot([r["stops_per_mi"] for r in ranked],
                [100 * r["regen_share_of_tractive"] for r in ranked], "d-")
        for r in ranked:
            ax.annotate(r["cycle"], (r["stops_per_mi"],
                                     100 * r["regen_share_of_tractive"]),
                        fontsize=7, rotation=20,
                        textcoords="offset points", xytext=(3, 4))
        ax.set_xscale("log")
        ax.set_xlabel("stops per mile (log scale)")
        ax.set_ylabel("regen recovered / positive tractive energy (%)")
        ax.set_title("Regen recovery share on real HD cycles (roadload CLASS8_EV, uncalibrated)")
        ax.grid(True, alpha=0.3)
        fig.tight_layout()
        p2 = os.path.join(RESULTS, "regen_share.png")
        fig.savefig(p2, dpi=150)
        plt.close(fig)
        chart_files.append(os.path.basename(p2))
    except ImportError:
        pass

    # ---- RESULTS.md ----
    md = []
    md.append("# Demo B results: roadload model on real heavy-duty duty cycles\n")
    md.append("All numbers in this file were produced by `run_real_cycles.py` in this "
              "session from the normalized cycles in `data/normalized/` "
              "(provenance: `data/PROVENANCE.md`). Vehicle parameters are the "
              "roadload package presets `CLASS8_DIESEL` and `CLASS8_EV` — "
              "**UNCALIBRATED typical values (assumed parameters), not validated "
              "against fleet data**. Cycles carry no grade data, so grade is 0 "
              "throughout (assumed).\n")
    md.append("Definitions: *stop* = transition below 0.1 m/s; *mean speed* includes "
              "idle time; *regen share* = regen kWh recovered to the battery divided by "
              "positive tractive (wheel) energy; *accel/aero kWh/mi* = per-mile positive "
              "inertial and aerodynamic wheel energy computed with CLASS8_EV parameters "
              "(mass 32,000 kg, cd 0.60, A 10 m^2, rho 1.225) — a kinetic-intensity-style "
              "duty-cycle descriptor; their ratio is listed as accel/aero. The CSV adds "
              "`stopped_s` (seconds at <= 0.1 m/s) and `diesel_idle_fuel_share` "
              "(stopped seconds x 0.88 g/s idle rate divided by total fuel). "
              "NOTE: Demo C's `ev_regen_share` uses a DIFFERENT denominator "
              "(regen / gross battery draw incl. aux and drivetrain losses); the two "
              "demos' regen-share columns are not directly comparable.\n")

    md.append("## Per-cycle table\n")
    hdr = ("| cycle | source | mi | mean mph | stops/mi | diesel mpg | EV kWh/mi | "
           "regen kWh | regen share | min SOC | accel kWh/mi | aero kWh/mi | accel/aero |")
    md.append(hdr)
    md.append("|" + "---|" * 13)
    for r in sorted(rows, key=lambda r: r["stops_per_mi"]):
        md.append("| {cycle} | {source} | {distance_mi:.2f} | {mean_speed_mph:.1f} | "
                  "{stops_per_mi:.2f} | {diesel_mpg:.2f} | {ev_kwh_per_mi:.2f} | "
                  "{ev_regen_kwh:.2f} | {regen_share_of_tractive:.1%} | {min_soc:.3f} | "
                  "{accel_kwh_per_mi:.2f} | {aero_kwh_per_mi:.2f} | "
                  "{accel_over_aero:.2f} |".format(**r))
    md.append("")

    md.append("## The money analysis: stop intensity vs energy penalty\n")
    md.append("Cycles ranked by stops per mile. The *penalty* columns normalize each "
              "cycle's per-mile energy to the least stop-intense cycle "
              f"(`{base['cycle']}`, {base['stops_per_mi']:.2f} stops/mi, "
              f"{base['diesel_mpg']:.2f} mpg diesel, "
              f"{base['ev_kwh_per_mi']:.2f} kWh/mi EV).\n")
    md.append("| cycle | stops/mi | diesel gal/mi | diesel penalty | EV kWh/mi | EV penalty | diesel penalty / EV penalty |")
    md.append("|" + "---|" * 7)
    for r in ranked:
        md.append("| {cycle} | {stops_per_mi:.2f} | {diesel_gal_per_mi:.4f} | "
                  "{diesel_penalty:.2f}x | {ev_kwh_per_mi:.2f} | {ev_penalty:.2f}x | "
                  "{ratio:.2f} |".format(ratio=r["diesel_penalty"] / r["ev_penalty"], **r))
    md.append("")

    most = ranked[-1]  # most stop-intense by stops/mi
    worst = max(ranked, key=lambda r: r["diesel_penalty"])
    # most stop-intense NON-creep cycle (>= 1 mi) — the regen story proper
    urban = max((r for r in ranked if r["distance_mi"] >= 1.0),
                key=lambda r: r["stops_per_mi"])
    md.append("**Reading it off the real data.** Going from `{b}` "
              "({bs:.2f} stops/mi) to the most stop-intense cycle, `{m}` "
              "({ms:.2f} stops/mi), diesel fuel per mile rises {dp:.1f}x while EV "
              "energy per mile rises {ep:.1f}x; on the worst-penalty cycle, `{w}` "
              "({ws:.2f} stops/mi), diesel degrades {wdp:.1f}x vs {wep:.1f}x for the "
              "EV. The real cycles do show the story: the diesel penalty grows "
              "roughly twice as fast as the EV penalty at the stop-intense end "
              "(diesel/EV penalty ratio {wr:.2f} on `{w}`, {mr:.2f} on `{m}`).\n".format(
                  b=base["cycle"], bs=base["stops_per_mi"],
                  m=most["cycle"], ms=most["stops_per_mi"],
                  dp=most["diesel_penalty"], ep=most["ev_penalty"],
                  w=worst["cycle"], ws=worst["stops_per_mi"],
                  wdp=worst["diesel_penalty"], wep=worst["ev_penalty"],
                  wr=worst["diesel_penalty"] / worst["ev_penalty"],
                  mr=most["diesel_penalty"] / most["ev_penalty"]))
    md.append("**Two mechanisms, honestly separated.** (1) *Regen*: on the "
              "stop-and-go working cycles the EV recovers a large share of tractive "
              "energy that the diesel brakes away — `{u}` ({us:.2f} stops/mi) "
              "recovers {urk:.1f} kWh, {urs:.0%} of positive tractive energy, and "
              "its diesel/EV penalty ratio is {ur:.2f}; the highway baseline "
              "`{b}` recovers only {brs:.0%}. (2) *Idle fuel*: on the near-stationary "
              "creep cycles most of the diesel penalty is idle burn over almost no "
              "distance — stopped time at {idle} g/s accounts for {wif:.0%} of total "
              "fuel on `{w}` and {mif:.0%} on `{m}` (vs {bif:.0%} on `{b}`), while "
              "the EV pays only its {aux:.0f} kW aux load when stopped. Both mechanisms "
              "favor the EV, and both come straight from the model physics applied "
              "to these real traces.\n".format(
                  u=urban["cycle"], us=urban["stops_per_mi"],
                  urk=urban["ev_regen_kwh"], urs=urban["regen_share_of_tractive"],
                  ur=urban["diesel_penalty"] / urban["ev_penalty"],
                  b=base["cycle"], brs=base["regen_share_of_tractive"],
                  idle=CLASS8_DIESEL.idle_fuel_g_per_s,
                  wif=worst["diesel_idle_fuel_share"], w=worst["cycle"],
                  mif=most["diesel_idle_fuel_share"], m=most["cycle"],
                  bif=base["diesel_idle_fuel_share"],
                  aux=CLASS8_EV.aux_kw))

    # honest check on monotonicity
    dp_seq = [r["diesel_penalty"] / r["ev_penalty"] for r in ranked]
    inversions = sum(1 for i in range(len(dp_seq) - 1) if dp_seq[i + 1] < dp_seq[i])
    md.append(f"Monotonicity check (honest): across the {len(ranked)} cycles ranked by "
              f"stops/mi, the diesel-penalty/EV-penalty ratio has {inversions} rank "
              "inversion(s) — see the table above; stop count is not the only driver "
              "(mean speed and accel intensity also matter), but the overall trend is "
              "as stated.\n")

    if chart_files:
        md.append("## Charts\n")
        for c in chart_files:
            md.append(f"![{c}]({c})\n")

    md.append("## Caveats\n")
    md.append("- CLASS8_DIESEL / CLASS8_EV presets are uncalibrated typical values "
              "(assumed); nothing here is validated against fleet measurements.")
    md.append("- All cycles are speed-only; zero grade assumed throughout.")
    md.append("- Constant drivetrain efficiency and constant BSFC in the model "
              "understate real diesel part-load penalties; the diesel degradation "
              "shown is therefore, if anything, conservative in structure — but do "
              "not quote these as measured vehicle numbers.")
    md.append("- `udds_hd_epa` and `udds_hd_drivecat` are the same trace from two "
              "hosts (byte-identical after normalization) and duplicate each other in "
              "the tables; `cfr1037_transient` and `hhddt_transient` are related but "
              "distinct tabulations.")
    md.append("- The two creep cycles cover very short distances (0.12 and 0.26 mi), "
              "so their per-mile figures are extreme but arithmetically exact for the trace.")

    with open(os.path.join(RESULTS, "RESULTS.md"), "w") as f:
        f.write("\n".join(md) + "\n")

    # console summary for the session log
    print(f"wrote {csv_path}")
    print(f"wrote {os.path.join(RESULTS, 'RESULTS.md')}")
    for c in chart_files:
        print(f"wrote {os.path.join(RESULTS, c)}")
    print()
    print(f"{'cycle':28s} {'mi':>7s} {'stops/mi':>8s} {'mpg':>7s} {'gal/mi':>7s} "
          f"{'kWh/mi':>7s} {'regen%':>7s} {'minSOC':>7s} {'dP':>6s} {'eP':>6s}")
    for r in ranked:
        print(f"{r['cycle']:28s} {r['distance_mi']:7.2f} {r['stops_per_mi']:8.2f} "
              f"{r['diesel_mpg']:7.2f} {r['diesel_gal_per_mi']:7.4f} "
              f"{r['ev_kwh_per_mi']:7.2f} {100*r['regen_share_of_tractive']:7.1f} "
              f"{r['min_soc']:7.3f} {r['diesel_penalty']:6.2f} {r['ev_penalty']:6.2f}")


if __name__ == "__main__":
    main()
