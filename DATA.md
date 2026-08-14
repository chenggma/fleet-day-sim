# Data sources, licences, and what this repository does and does not ship

Per-file provenance — exact URLs, download dates, byte counts, sha256 hashes,
and what went wrong on the way — lives next to the data it describes:

| file | covers |
|---|---|
| `fleetops/data/PROVENANCE.md` | tariff, diesel prices, charger inventory |
| `demos/demo_b_fleetdna/data/PROVENANCE.md` | drive cycles |
| `demos/demo_b_fleetdna/DATA.md` | what each cycle represents operationally |
| `demos/demo_c_pems/README.md` | corridor travel times (an input from elsewhere) |

## What ships

| artifact | source | licence |
|---|---|---|
| `fleetops/data/tariff_sce_tou_ev_9.json` | **my transcription** of SCE Schedule TOU-EV-9, with a page citation on every value | MIT, with the transcription's own simplifications listed in the file |
| `fleetops/data/afdc_ca_dcfc_mdhd.geojson` | NREL Alternative Fuels Data Center, 45 California public MD/HD DC fast chargers | **CC0 1.0** (public domain dedication, per data.gov) |
| `fleetops/data/eia_ca_diesel_weekly.xls` | U.S. Energy Information Administration, CA on-highway retail diesel | U.S. government work, public domain |
| `demos/demo_b_fleetdna/data/raw/*.csv` | NLR (formerly NREL) DriveCAT drive cycles, several authored by CARB/WVU or EPA | U.S. national-lab and state-agency publications; see the caveat below |
| `demos/demo_c_pems/results/corridor_energy.csv` | corridor travel times produced by a separate repository from Caltrans data | see that repository's DATA.md |

Everything else is code, MIT, under `LICENSE`.

## What does not ship, and why

**The two SCE PDFs** — `ELECTRIC_SCHEDULES_TOU-EV-9.pdf` (the CPUC-filed
tariff sheets) and `sce_tou_ev_789_factsheet.pdf`. Both were downloaded as
*evidence for a transcription*, and both were recorded at download time as
"not redistributed beyond this repo"; the fact sheet is additionally marked
SCE-copyrighted. Publishing this repository is exactly the redistribution
those notes ruled out, so the PDFs are excluded.

What ships instead is the thing the code actually reads:
`fleetops/data/tariff_sce_tou_ev_9.json`, in which **every rate value carries
the page of the filed schedule it came from**, so any reader can pull the
schedule themselves and check the transcription line by line. The exact
source URL, the filing identifier (Advice 5829-E, Sheet 91208-E, effective
2026-06-01) and the sha256 of each PDF are in
`fleetops/data/PROVENANCE.md`, which is enough to obtain and verify the same
documents.

## A caveat worth stating

The drive-cycle provenance table records publisher, exact URL, and sha256 for
every trace, but **no explicit licence text was captured** for the DriveCAT
CSVs. They are published by a U.S. national laboratory at a `.gov` address,
several of them are cycles authored by CARB, WVU or EPA, and heavy-duty drive
cycles of this kind are routinely redistributed in the literature and inside
tools such as NREL's own FASTSim — so the practical position is that these
are public-domain government publications. That is a reasonable inference,
not a licence I read. If a publisher takes a different view, these files are
removable without touching the code: `normalize_cycles.py` regenerates the
normalised traces from the raw downloads.

## Reproducibility

Reproducible from committed inputs: the whole test suite, every figure, and
every simulation result — `python3 -m unittest discover -s tests`,
`python3 figures/make_figures.py`, and any of the `fleetops` entry points.
The engine is RNG-free and the sampler is seeded, so reruns are
byte-identical.

Needs a third-party package: only the FASTSim crosscheck
(`pip install -r requirements-crosscheck.txt`). Its output is committed, so
the figure that depends on it regenerates without it.
