# demo_c_pems/results — corridor travel times (input, not produced here)

`corridor_energy.csv` holds I-710 corridor travel times and per-departure
energy from the PeMS corridor analysis. `fleetops.make_representative` reads
it to give the representative drayage day realistic leg durations by hour and
direction, instead of assuming a constant speed.

**It is produced by a different repository** — the corridor twin — from
official Caltrans PeMS D7 exports. Only the results are carried here, so this
repository has no PeMS dependency and no extraction code to keep in sync. The
extraction pipeline, its provenance records, and the raw-data licensing
discussion live with the code that produced them.
