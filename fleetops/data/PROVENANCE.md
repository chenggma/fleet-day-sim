# Data provenance — fleetops/data/

All files below were obtained read-only (curl GET / WebFetch) on
2026-07-25 in this session. No account, login, or form submission was
used. sha256 computed with `shasum -a 256`.

## afdc_ca_dcfc_mdhd.geojson

- What: 45 public DC-fast-charging stations in California rated for
  medium/heavy-duty vehicles, from the AFDC Alternative Fueling Station
  database. GeoJSON FeatureCollection; query filter:
  `fuel_type_code='ELEC' AND state='CA' AND ev_dc_fast_num>0 AND
  status_code='E' AND access_code='public' AND
  maximum_vehicle_class IN ('HD','MD')`, fields id, station_name,
  address, city, lat/lon, ev_dc_fast_num, ev_connector_types,
  ev_network, maximum_vehicle_class, access/status codes, open_date,
  date_last_confirmed. (The unfiltered CA ELEC DCFC count on the same
  layer was 2,754; the MD/HD-capable public subset is 45.)
- Source URL:
  https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/Alternative_Fueling_Stations/FeatureServer/0/query
  (GET, f=geojson, orderByFields=id) — the USDOT Bureau of
  Transportation Statistics NTAD mirror of the NREL/AFDC station
  database, reached via DOI 10.21949/1522013 from the data.gov record
  "Alternative Fueling Stations".
- Publisher: USDOT/BTS (mirror, "updated daily"); original publisher
  NREL Alternative Fuels Data Center. data.gov lists the license as
  Creative Commons Public Domain Zero 1.0.
- Download outcome: SUCCESS. 23,497 bytes, 45 features.
- sha256: b0886742c87a620a5de59e73f9e20d043bf2724cac82fbdbebf7bf7e8742bb3a
- Field caveat: the AFDC schema has NO per-plug power (kW) field;
  wherever fleetops needs kw_per_plug for these stations it is ASSUMED
  and labeled as such in the scenario files.

## sce_tou_ev_789_factsheet.pdf

- What: "Business Rate Basics — Rate Schedules TOU-EV-7, TOU-EV-8,
  TOU-EV-9" (SCE, ©2025, NR-1516-V1-1118, 07/2025 accessible version).
  Used to encode the verified TOU-EV-9 STRUCTURE in
  tariff_sce_tou_ev_9.json: eligibility (>500 kW separately-metered EV
  charging), the three charge types (customer charge, TOU energy,
  Facilities-Related Demand on monthly max kW — "currently not
  applicable until determined and authorized by the Commission"),
  season boundaries (summer Jun 1–Sep 30, winter Oct 1–May 31) and TOU
  windows (summer weekday On-Peak 4–9 p.m.; summer weekend Mid-Peak
  4–9 p.m.; winter all days Super Off-Peak 8 a.m.–4 p.m., Mid-Peak
  4–9 p.m., Off-Peak otherwise).
- Source URL:
  https://www.sce.com/sites/default/files/custom-files/PDF_Files/TOU-EV-7_8_9_Rate_Fact_Sheet_072025_Accessible.pdf
- Publisher: Southern California Edison (public web page).
- License note: SCE-copyrighted informational sheet, retained as
  verification evidence only; not redistributed beyond this repo.
- Download outcome: SUCCESS. 503,106 bytes.
- sha256: e719c95402f8bd8471c9b96c0b1d62f899afa6598abc33d95ba96ca2de9b7e29
- IMPORTANT: the fact sheet contains NO $/kWh or $/kW values. It was
  used only to encode the tariff STRUCTURE; the dollar values were
  PLACEHOLDER until 2026-07-25, when they were transcribed from the
  filed schedule PDF below.

## ELECTRIC_SCHEDULES_TOU-EV-9.pdf

- What: the CPUC-filed SCE Schedule TOU-EV-9 tariff sheets (9 pages).
  Rates pages: PDF p.2 = Revised Cal. P.U.C. Sheet No. 91208-E
  (below 2 kV), p.3 = 91209-E (2-50 kV), p.4 = 91210-E (above 50 kV),
  all Advice 5829-E, submitted May 27 2026, EFFECTIVE Jun 1 2026.
  TOU period table and season dates: p.5 (Sheet 66652-E, Special
  Condition 2). Demand-charge suspension since 2019-03-01: pp.1, 6.
  Source of every REAL-TRANSCRIBED value in tariff_sce_tou_ev_9.json.
- Source URL / path: SCE public tariff book library on SharePoint,
  server path /teams/Public/TM2/Shared Documents/Public/Regulatory/
  Tariff-SCE Tariff Books/Electric/Schedules/General Service &
  Industrial Rates/ELECTRIC_SCHEDULES_TOU-EV-9.pdf on
  edisonintl.sharepoint.com, reached via the "General Service/
  Industrial Rates" folder link (share id
  EszM_J-L6AhFmonA_791cIUBjKqTWzn4Qap-XVMbdqNQ4A) on
  https://www.sce.com/regulatory/regulatory-information/tariff-books/rates-pricing-choices
  (anonymous public share; read-only browsing, no account or login).
- Publisher: Southern California Edison (CPUC-filed tariff).
- License note: public regulatory filing, retained as transcription
  evidence; not redistributed beyond this repo.
- Download outcome: SUCCESS (2026-07-25), with one honest oddity: the
  stored object is the PDF wrapped in a single multipart/form-data
  envelope (boundary + Content-Disposition header around the %PDF
  body; SharePoint-side artifact). File listed as 730,981 bytes;
  the extracted PDF payload is 730,754 bytes and parses as a clean
  9-page PDF 1.4.
- sha256 (extracted PDF, the file committed here):
  2c4ca070820e7491ca567ed27d893920b4bc455654aeae539687d7c4c8413b8f
- sha256 (raw as-downloaded multipart wrapper, not committed):
  78444effb78d9ae85eab9175380eb6e7056814a34e9c89b2a8fafb8ee00f7b71
- Transcription choice (documented in tariff_sce_tou_ev_9.json):
  Bundled Service, below 2 kV (PDF p.2); each energy value = Total
  Delivery + Generation UG + Fixed Recovery Charge 0.00365 + MCAM
  0.00146 $/kWh. Excluded (stated simplifications): CARE, Power
  Factor Adjustment, DWR Energy Credit (0.00000), DA/CCA variants,
  taxes/franchise fees, holiday calendar, other voltage classes.

## eia_ca_diesel_weekly.xls

- What: EIA "Weekly California No 2 Diesel Retail Prices (Dollars per
  Gallon)", series EMD_EPD2D_PTE_SCA_DPG — the California line of the
  EIA Weekly Retail On-Highway Diesel Prices survey. Full weekly
  history; latest row at download: 2026-07-20 -> $6.471/gal, which is
  the REAL-EIA value in diesel_price_ca_eia.json.
- Source URL:
  https://www.eia.gov/dnav/pet/hist_xls/EMD_EPD2D_PTE_SCA_DPGw.xls
  (the XLS download behind the eia.gov dnav history page for the
  series; keyless GET, HTTP 200, 113,664 bytes).
- Publisher: U.S. Energy Information Administration. EIA data are
  public domain (U.S. federal government work).
- Download outcome: SUCCESS (2026-07-25).
- sha256: 175074c7d3046a47a7cc9b281ff2b53357b8608df1f3492a1c0c21e8c51a9be9

## diesel_price_ca_eia.json

- Hand-encoded in this repo from the latest row of
  eia_ca_diesel_weekly.xls above (value read programmatically with
  xlrd, not typed from memory): $6.471/gal, week of 2026-07-20,
  status REAL-EIA. Consumed by fleetops/run_day.default_sim_config();
  if absent, the code falls back to the old ASSUMED $5.00/gal and
  labels outputs ASSUMED.

## Generated in this repo (no external download)

- tariff_sce_tou_ev_9.json — structure hand-encoded from the fact sheet
  above; dollar values REAL-TRANSCRIBED 2026-07-25 from
  ELECTRIC_SCHEDULES_TOU-EV-9.pdf (per-value page citations inside the
  file; PLACEHOLDER before that date).
- ../examples/representative/* — REPRESENTATIVE scenario emitted by
  ../make_representative.py (seed 42) from the Demo B normalized cycles
  and Demo C corridor_energy.csv already covered by
  demos/*/data/PROVENANCE.md. The schedule/fleet content is SYNTHETIC
  (seeded RNG), labeled REPRESENTATIVE — not customer data.
  2026-07-25: config.json regenerated (same seed 42; schedule/legs/
  fleet/chargers byte-identical) to add the charge_policy note.
- ../results/*_smart_baseline.* and ../results/policy_bracket.csv —
  generated 2026-07-25 by ../run_day.py, ../sweep_electrification.py,
  ../sweep_sites.py (--policy smart_baseline) and
  ../compare_policies.py from the REPRESENTATIVE (SYNTHETIC, seeded)
  scenario above; deterministic, no external data. The unsuffixed
  result files are the naive_greedy policy and were verified
  byte-identical after the policy refactor. 2026-07-25 (later the same
  day): ALL result files regenerated with the REAL-TRANSCRIBED tariff
  values and the REAL-EIA diesel price; physical outcomes (completion,
  lateness, kWh, gal) unchanged, dollars and provenance labels
  changed. Remaining caveat: roadload presets UNCALIBRATED.

## Failures / dead ends (recorded per honesty rules)

- developer.nrel.gov (the documented AFDC API host): DNS resolution
  FAILED (nrel.gov zone dead, as known); not used.
- https://afdc.energy.gov/data_download: page loads (HTTP 200) but the
  bulk download is gated behind an email form (FORM action
  "/data_download"); form submission is prohibited for this session, so
  this path was NOT used.
- afdc.energy.gov has no keyless JSON API endpoint (probed
  /api/alt-fuel-stations/v1.json and /stations/api/... — both return the
  HTML site shell, not data).
- catalog.data.gov CKAN API (`/api/3/action/package_search`) returned
  HTTP 404; the dataset page itself resolved fine via WebFetch and led
  to the BTS ArcGIS layer that was used.
- library.sce.com (historical host for the tariff book PDFs): still
  effectively dead 2026-07-25 — the name now CNAMEs to
  d2lwug69nzfom9.cloudfront.net, which has NO A record (verified via
  default resolver and 8.8.8.8); Wayback shows the old URLs started
  302-redirecting to SCE's SharePoint in 2022. RESOLVED later the
  same session: the tariff book now lives on edisonintl.sharepoint.com
  (public anonymous share linked from the sce.com tariff-books pages),
  which is where ELECTRIC_SCHEDULES_TOU-EV-9.pdf above was fetched.
  Direct curl of the SharePoint URL returns a login redirect (403/
  OAuth); the fetch required a JS-capable browser session on the
  public share link (read-only, no account, no login credentials).
