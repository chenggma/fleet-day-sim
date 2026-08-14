# Demo B cycle descriptions

One paragraph per normalized cycle. Operational descriptions below are taken
strictly from `data/PROVENANCE.md` (which records the publishers' own
descriptions); no operational details have been invented. Durations, distances,
and speeds are the measured values from the normalized traces recorded in
PROVENANCE.md.

## drayage_creep_queue (port drayage)
NLR (formerly NREL) DriveCAT cycle 003, "POLA-POLB drayage creep queue": a port
drayage creep/queue cycle from vehicles at the Ports of Los Angeles and Long
Beach, per the site's description. 1,330 s, 0.26 mi, max 5.57 m/s — almost
entirely queue creeping, 23.33 stops/mi. This is the container-terminal
gate-queue portion of drayage work in isolation.

## drayage_composite (port drayage)
NLR DriveCAT cycle 007, the four-mode POLA/POLB drayage composite (creep queue,
local, metro highway, near dock, per the source description). 7,196 s and
35.21 mi, spanning queue creeping through metro-highway running — the closest
thing in this set to a full drayage tour.

## baltimore_parcel_delivery (urban delivery)
NLR DriveCAT cycle 002, a parcel delivery truck cycle from Baltimore, MD
operations (source description). 3,853 s, 20.46 mi, 1.91 stops/mi — repeated
stop-and-go typical of the delivery vocation as captured in the source trace.

## hhddt_creep (creep segment)
NLR DriveCAT cycle 012, the CARB HHDDT creep-mode segment (cycle by CARB/West
Virginia University, per DriveCAT's crediting). 253 s, 0.12 mi, max 3.67 m/s.
The shortest trace in the set; represents the creep mode of the CARB
Heavy Heavy-Duty Diesel Truck schedule.

## hhddt_cruise (highway)
NLR DriveCAT cycle 013, the CARB HHDDT cruise-mode segment (CARB/WVU). 2,083 s,
23.07 mi, mean 17.82 m/s, 0.26 stops/mi — the highway-cruise end of the
HHDDT schedule and the least stop-intense cycle in this set.

## hhddt_transient (mixed urban)
NLR DriveCAT cycle 014, the CARB HHDDT transient-mode segment (CARB/WVU).
668 s, 2.85 mi — the transient (accelerate/decelerate) mode of the HHDDT
schedule.

## hhddt_composite (mixed)
NLR DriveCAT cycle 015, the CARB HHDDT four-mode composite (CARB/WVU). 3,604 s,
26.05 mi. Its normalized distance matches the distance in DriveCAT's own
metrics table (26.05 mi) exactly.

## udds_hd_drivecat and udds_hd_epa (urban)
The EPA Heavy-Duty Urban Dynamometer Driving Schedule (HD-UDDS) from two
independent hosts: NLR DriveCAT cycle 016 and EPA's own huddscol.txt. 1,060 s,
5.55 mi each. After normalization the two files are byte-identical, so they are
the same trace served twice — kept both as a cross-host integrity check, and
they duplicate each other in every results table.

## cfr1037_transient (mixed urban)
The "Heavy-Duty Transient Test Cycle" tabulated in 40 CFR Part 1037 Appendix A,
extracted from the official eCFR API XML. 668 rows, 2.84 mi. Related to the
CARB HHDDT transient (EPA's regulatory transient was adapted from it, per
PROVENANCE.md) but NOT sample-identical to `hhddt_transient` (max pointwise
difference 3.73 m/s); the two are distinct tabulations and both are kept.

## Not included here
The three Fleet DNA representative day cycles (drayage, local delivery,
long haul, with grade columns) were downloaded and hashed but kept raw-only:
their 5-20 h durations exceed the 120-7,200 s single-cycle sanity gate. None
of the normalized cycles above includes grade; the roadload runs assume 0%
grade throughout.
