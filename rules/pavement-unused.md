# Taxiway or stand has no taxi route and no ramp start

severity: warning
check: pavement_unused
min_m2: 200

Fix: Every taxiway gets a route along its centreline; every stand (dispersal stub, shelter spur, apron) gets a ramp start, nose towards the taxiway, and a lead-in route where it is 20 m or longer.

Found on UKLJ 2026-12-18: 11 stubs were drawn without a ramp start or a route.
