#!/usr/bin/env python3
"""Normalize real heavy-duty drive-cycle files to seconds,speed_mps CSVs.

Stdlib only. Reads raw files downloaded from NLR DriveCAT (www.nlr.gov,
formerly NREL DriveCAT), EPA (epa.gov), and eCFR (40 CFR Part 1037 App. A),
converts mph -> m/s, resamples to 1 Hz (zero-order hold for any gap), and
runs sanity checks. Prints a stats table. No speed values are invented:
every output sample is a source sample (or a hold of the previous source
sample across a time gap).

Sanity gates (a cycle FAILS if violated):
  max speed < 45 m/s, no negative speeds, 120 s <= duration <= 7200 s,
  nonzero movement.
"""
import csv
import math
import os
import sys

MPH_TO_MPS = 0.44704
RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "raw")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "normalized")

# (raw filename, output name, format)
# format "csv": header line, col0 = time s, col1 = speed mph, optional col2 grade ratio
# format "epa_txt": 3 header lines, tab-separated time-s / speed-mph
# format "cfr_csv": header line time_s,speed_mph
FILES = [
    ("003_nrel-pola-polb-drayage-creep-queue.csv", "drayage_creep_queue", "csv"),
    ("007_nrel-pola-polb-drayage-composite.csv", "drayage_composite", "csv"),
    ("002_nrel-baltimore-parcel-delivery.csv", "baltimore_parcel_delivery", "csv"),
    ("012_hhddt-creep-segment.csv", "hhddt_creep", "csv"),
    ("013_hhddt-cruise-segment.csv", "hhddt_cruise", "csv"),
    ("014_hhddt-transient-segment.csv", "hhddt_transient", "csv"),
    ("015_carb-hhddt-composite.csv", "hhddt_composite", "csv"),
    ("016_udds-hd.csv", "udds_hd_drivecat", "csv"),
    ("huddscol.txt", "udds_hd_epa", "epa_txt"),
    ("cfr1037_appendix_a_transient.csv", "cfr1037_transient", "cfr_csv"),
]


def read_pairs(path, fmt):
    """Return list of (t_seconds, speed_mph, grade_or_None)."""
    rows = []
    with open(path, newline="") as f:
        if fmt == "epa_txt":
            lines = f.read().splitlines()
            for ln in lines[3:]:
                parts = ln.replace("\r", "").split("\t")
                if len(parts) >= 2 and parts[0].strip():
                    rows.append((float(parts[0]), float(parts[1]), None))
        else:
            r = csv.reader(f)
            header = next(r)
            has_grade = fmt == "csv" and len(header) >= 3 and "grade" in header[2].lower()
            for parts in r:
                if not parts or not parts[0].strip():
                    continue
                g = float(parts[2]) if has_grade else None
                rows.append((float(parts[0]), float(parts[1]), g))
    return rows


def resample_1hz(rows):
    """Zero-order hold to integer seconds starting at 0. Returns (samples, n_held)."""
    out = []
    held = 0
    t0 = rows[0][0]
    i = 0
    t_end = rows[-1][0]
    t = t0
    while t <= t_end:
        while i + 1 < len(rows) and rows[i + 1][0] <= t:
            i += 1
        exact = math.isclose(rows[i][0], t, abs_tol=1e-9)
        if not exact:
            held += 1
        out.append((int(round(t - t0)), rows[i][1], rows[i][2]))
        t += 1.0
    return out, held


def main():
    os.makedirs(OUT, exist_ok=True)
    print(f"{'cycle':32s} {'n':>6s} {'dur_s':>6s} {'dist_mi':>8s} {'vmax_mps':>8s} "
          f"{'vmean_mps':>9s} {'stops/mi':>8s} {'held':>5s} gate")
    any_fail = False
    for raw_name, out_name, fmt in FILES:
        path = os.path.join(RAW, raw_name)
        rows = read_pairs(path, fmt)
        samples, held = resample_1hz(rows)
        speeds = [s * MPH_TO_MPS for _, s, _ in samples]
        grades = [g for _, _, g in samples]
        has_grade = all(g is not None for g in grades)

        dur = len(speeds) - 1  # first sample is t=0
        # trapezoidal distance at 1 Hz
        dist_m = sum((speeds[k] + speeds[k + 1]) / 2.0 for k in range(len(speeds) - 1))
        dist_mi = dist_m / 1609.344
        vmax = max(speeds)
        moving = [v for v in speeds if v > 0.1]
        vmean = (sum(speeds) / len(speeds)) if speeds else 0.0
        # stops: transitions from moving (>0.1 m/s) to stopped
        stops = 0
        was_moving = False
        for v in speeds:
            if v > 0.1:
                was_moving = True
            elif was_moving:
                stops += 1
                was_moving = False
        stops_per_mi = stops / dist_mi if dist_mi > 0 else float("inf")

        fails = []
        if vmax >= 45.0:
            fails.append("vmax>=45")
        if min(speeds) < 0:
            fails.append("negative speed")
        if not (120 <= dur <= 7200):
            fails.append(f"duration {dur}s outside 120-7200")
        if dist_m <= 0 or not moving:
            fails.append("no movement")
        gate = "PASS" if not fails else "FAIL: " + ",".join(fails)
        if fails:
            any_fail = True

        out_path = os.path.join(OUT, out_name + ".csv")
        with open(out_path, "w", newline="") as f:
            w = csv.writer(f)
            if has_grade:
                w.writerow(["seconds", "speed_mps", "grade_ratio"])
                for (t, s, g) in samples:
                    w.writerow([t, f"{s * MPH_TO_MPS:.5f}", f"{g:.5f}"])
            else:
                w.writerow(["seconds", "speed_mps"])
                for (t, s, _) in samples:
                    w.writerow([t, f"{s * MPH_TO_MPS:.5f}"])

        print(f"{out_name:32s} {len(speeds):6d} {dur:6d} {dist_mi:8.2f} {vmax:8.2f} "
              f"{vmean:9.2f} {stops_per_mi:8.2f} {held:5d} {gate}")
    return 1 if any_fail else 0


if __name__ == "__main__":
    sys.exit(main())
