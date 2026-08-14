#!/usr/bin/env python3
"""Extract the 40 CFR Part 1037 Appendix A heavy-duty transient test cycle
(time vs speed table) from the eCFR API XML into a CSV.

Stdlib only. This is the same extraction that was run in-session on
2026-07-25 to produce data/raw/cfr1037_appendix_a_transient.csv from
data/raw/cfr1037_appendix_a.xml (fetched from
https://www.ecfr.gov/api/versioner/v1/full/2026-07-01/title-40.xml?part=1037&appendix=Appendix%20A%20to%20Part%201037).
Rerunning it reproduces the CSV byte-for-byte.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
XML = os.path.join(HERE, "data", "raw", "cfr1037_appendix_a.xml")
OUT = os.path.join(HERE, "data", "raw", "cfr1037_appendix_a_transient.csv")


def main():
    xml = open(XML).read()
    rows = re.findall(r"<TR>(.*?)</TR>", xml, re.S)
    data = []
    for r in rows[1:]:  # rows[0] is the Time/Speed header row
        cells = [
            re.sub(r"<[^>]+>", "", c).strip()
            for c in re.findall(r"<T[HD][^>]*>(.*?)</T[HD]>", r, re.S)
        ]
        if len(cells) >= 2 and cells[0]:
            data.append((int(cells[0]), float(cells[1])))
    ts = [t for t, _ in data]
    assert ts == list(range(ts[0], ts[0] + len(ts))), "non-contiguous time axis"
    with open(OUT, "w") as f:
        f.write("time_s,speed_mph\n")
        for t, s in data:
            f.write(f"{t},{s}\n")
    print(f"wrote {OUT}: n={len(data)}, t={ts[0]}..{ts[-1]}, "
          f"max mph={max(s for _, s in data)}")


if __name__ == "__main__":
    sys.exit(main())
