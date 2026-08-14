# Demo B data provenance

All files below were downloaded read-only (curl GET / eCFR public API) on
2026-07-25 in this session. sha256 hashes were computed with `shasum -a 256`
on the files as saved in `data/raw/`. Normalized copies in `data/normalized/`
were produced by `../normalize_cycles.py` (stdlib only; mph -> m/s at
0.44704, 1 Hz zero-order hold; the "held" count in its output was 0 for every
kept cycle, i.e. no samples were interpolated or invented).

## Source access notes (recorded honestly)

- `nrel.gov` (www/docs/data subdomains) was UNREACHABLE: DNS returned no
  records via the local resolver and via two independent DoH resolvers
  (cloudflare-dns.com, dns.google) — the .gov TLD returned no delegation for
  nrel.gov on 2026-07-25. The lab's site now lives at **nlr.gov** ("National
  Laboratory of the Rockies" per the site's own footer/social links; the
  DriveCAT contact email on the page is drivecat@NLR.gov). DriveCAT is live at
  https://www.nlr.gov/transportation/drive-cycle-tool and serves its cycle
  CSVs from https://www.nlr.gov/docs/libraries/transportation/csv/<file>
  (path taken from the page's own `getData()` JavaScript; no login, plain GET).
- `https://data.nlr.gov/submissions/42` (Fleet DNA submission) loads, but the
  three Fleet DNA "representative" cycles were downloaded from the DriveCAT
  CSV endpoint above, which lists them in its public table.
- `ecfr.gov` HTML pages redirect to a bot-check (unblock.federalregister.gov)
  and were NOT scraped; the documented public eCFR API
  (`/api/versioner/v1/full/...`) served the Part 1037 appendix XML directly.
- `ww2.arb.ca.gov` returned HTTP 403 to probes; no CARB-hosted trace file was
  obtained directly from arb.ca.gov. The HHDDT traces here come from DriveCAT
  (which credits CARB/West Virginia University) and from EPA's codification of
  the transient cycle in 40 CFR Part 1037 Appendix A.
- `catalog.data.gov/api/3/action/package_search` returned 404 (API gone or
  moved); not used.

## Raw files (data/raw/)

Common format for DriveCAT CSVs: header `Time (seconds),Speed (mph)`, 1 Hz.
Speed unit in ALL raw files is mph. Sample count below = data rows
(excluding headers).

| file | source URL | publisher | what it is | sha256 | samples | duration |
|---|---|---|---|---|---|---|
| `003_nrel-pola-polb-drayage-creep-queue.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/003_nrel-pola-polb-drayage-creep-queue.csv | NLR (formerly NREL) DriveCAT | Port drayage creep/queue cycle from vehicles at Ports of LA/Long Beach (site description) | `f99d628b8df800ae5837719443f3c16ff1b1e08e423065f9a33e68569d836d3a` | 1331 | 1330 s |
| `007_nrel-pola-polb-drayage-composite.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/007_nrel-pola-polb-drayage-composite.csv | NLR DriveCAT | Four-mode POLA/POLB drayage composite (creep queue, local, metro highway, near dock) | `8b1b804e6fc734251184d387957a15a7960319a1fac6657b488064b080d439f0` | 7197 | 7196 s |
| `002_nrel-baltimore-parcel-delivery.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/002_nrel-baltimore-parcel-delivery.csv | NLR DriveCAT | Parcel delivery truck cycle from Baltimore, MD operations | `5aad5e09062255fb12d62aa197e71514f16b6d282ac7b625bea53c811a1ddc30` | 3854 | 3853 s |
| `012_hhddt-creep-segment.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/012_hhddt-creep-segment.csv | NLR DriveCAT (cycle by CARB/WVU) | CARB HHDDT creep-mode segment | `90a7352fa1f9f12699c346082900486c298543abce5e470eeacfc906e721ae0b` | 254 | 253 s |
| `013_hhddt-cruise-segment.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/013_hhddt-cruise-segment.csv | NLR DriveCAT (cycle by CARB/WVU) | CARB HHDDT cruise-mode segment | `1d41fe17503c05ab8821e6ec859d8522661b8a18470aa81d616f34bb3256ea44` | 2084 | 2083 s |
| `014_hhddt-transient-segment.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/014_hhddt-transient-segment.csv | NLR DriveCAT (cycle by CARB/WVU) | CARB HHDDT transient-mode segment | `7d2bc09eb8077c4a999fe314928fe6c9c61ee7c67e3277a39950b3f4553844d3` | 669 | 668 s |
| `015_carb-hhddt-composite.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/015_carb-hhddt-composite.csv | NLR DriveCAT (cycle by CARB/WVU) | CARB HHDDT four-mode composite | `30037294e636f845afa78c8082b469c2e2db2534f5bacb108a791db99683bd6c` | 3605 | 3604 s |
| `016_udds-hd.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/016_udds-hd.csv | NLR DriveCAT (cycle by EPA) | Heavy-duty UDDS | `51af422fa69814e0a2cff56df0729b647b79b5fcdfd8fb70f6fda76e34317040` | 1061 | 1060 s |
| `huddscol.txt` | https://www.epa.gov/sites/default/files/2015-10/huddscol.txt | U.S. EPA | Heavy-Duty Urban Dynamometer Driving Schedule (HD-UDDS), tab-separated, 3 header lines | `6c435de5124fda93b3bd5986487c59a1fbfe4cc3c4d49a7ec8597fc3b10b762a` | 1061 | 1060 s |
| `cfr1037_appendix_a.xml` | https://www.ecfr.gov/api/versioner/v1/full/2026-07-01/title-40.xml?part=1037&appendix=Appendix A to Part 1037 | eCFR (US GPO/OFR; regulation by EPA) | 40 CFR Part 1037 Appendix A "Heavy-Duty Transient Test Cycle" — official XML with the full time/speed table | `1cc19d415dbb092fe42036a79a1d7e8c0a18e5297522e33814b7277fe57dbf92` | 668 table rows | 668 s |
| `cfr1037_appendix_a_transient.csv` | derived in-session from `cfr1037_appendix_a.xml` by `../extract_cfr1037.py` (columns time_s, speed_mph) | (derived) | CSV of the Appendix A table, 668 contiguous 1 Hz rows, max 47.54 mph | `713f76e9abd03e586483602510538c28e2967be8a28fabb1a1b1079d308bc139` | 668 | 668 s |
| `drayage-representative.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/drayage-representative.csv | NLR DriveCAT / Fleet DNA | Class 8 drayage representative day cycle (Fleet DNA data to 2019; NLR-Toyota); has Grade column | `139ed2b9fbb3cae0acc88031e90941125c89a4e8670d4675284fba13874e5e08` | 20956 | ~5.8 h |
| `local-delivery-representative.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/local-delivery-representative.csv | NLR DriveCAT / Fleet DNA | Class 8 local delivery representative day cycle; has Grade column | `807f012f8d067d3ca9d2aa14b14962a6393bbde5c6aa5d6d63cb4f0f7482eb5d` | 17998 | ~5.0 h |
| `long-haul-representative.csv` | https://www.nlr.gov/docs/libraries/transportation/csv/long-haul-representative.csv | NLR DriveCAT / Fleet DNA | Class 8 long-haul representative day cycle; has Grade column | `9b8a48db27ea3de8be64995f5af6fbef1ad6d5029dce142d2e22d417bf198df6` | 71025 | ~19.7 h |

Full 64-char hashes: see `raw/hashes.txt` (generated by `shasum -a 256`).

The three Fleet DNA representative day cycles are KEPT RAW ONLY: their
durations (5–20 h) exceed this demo's 120–7200 s sanity gate for single
cycles, so they were not normalized. Their headers are
`Time (seconds),Speed (mph),Grade (rise/run),Key On/Off (1/0),Engine Speed (rpm),Engine Torque (Nm),Engine Power (kW)`.

## Normalized files (data/normalized/)

Produced by `normalize_cycles.py`; format `seconds,speed_mps` (no grade
column — none of the normalized sources provides grade). All gates passed;
zero held/interpolated samples. Stats below are the script's actual output
from this session (distance via trapezoid at 1 Hz; stop = transition below
0.1 m/s):

| cycle | samples | duration s | miles | vmax m/s | vmean m/s | stops/mi |
|---|---|---|---|---|---|---|
| drayage_creep_queue | 1331 | 1330 | 0.26 | 5.57 | 0.31 | 23.33 |
| drayage_composite | 7197 | 7196 | 35.21 | 28.68 | 7.87 | 0.77 |
| baltimore_parcel_delivery | 3854 | 3853 | 20.46 | 27.58 | 8.54 | 1.91 |
| hhddt_creep | 254 | 253 | 0.12 | 3.67 | 0.79 | 24.14 |
| hhddt_cruise | 2084 | 2083 | 23.07 | 26.51 | 17.82 | 0.26 |
| hhddt_transient | 669 | 668 | 2.85 | 21.23 | 6.86 | 1.40 |
| hhddt_composite | 3605 | 3604 | 26.05 | 26.51 | 11.63 | 0.50 |
| udds_hd_drivecat | 1061 | 1060 | 5.55 | 25.93 | 8.42 | 2.52 |
| udds_hd_epa | 1061 | 1060 | 5.55 | 25.93 | 8.42 | 2.52 |
| cfr1037_transient | 668 | 667 | 2.84 | 21.25 | 6.85 | 1.76 |

## Cross-checks performed in this session

- `udds_hd_epa` (EPA huddscol.txt) vs `udds_hd_drivecat` (DriveCAT 016):
  normalized files are byte-identical (`diff` clean) — two independent hosts
  serve the same HD-UDDS trace.
- `cfr1037_transient` (40 CFR 1037 App. A) vs `hhddt_transient` (DriveCAT):
  same length (668 data seconds), nearly identical aggregate stats
  (2.84 vs 2.85 mi), but NOT sample-identical (max pointwise diff 3.73 m/s
  under a 1 s alignment offset). These are related but distinct tabulations:
  EPA's regulatory transient cycle was adapted from the CARB HHDDT transient.
  Both are kept; do not treat them as the same trace.
- HHDDT composite normalized distance (26.05 mi) matches the distance shown
  in DriveCAT's own metrics table (26.05) exactly.

## Not obtained

- No file was obtained from arb.ca.gov directly (403 to probes).
- Nothing was synthesized: every normalized sample traces to a downloaded
  source row.
