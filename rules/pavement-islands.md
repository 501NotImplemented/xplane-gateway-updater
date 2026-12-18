# Pavement is not connected to the runway system

severity: warning
check: pavement_islands
min_m2: 200

Fix: Compare with imagery: a taxiway that leads to it is probably missing. Old pavement nobody taxies on belongs in a draped polygon (non-movement-pavement).

Found on UKLJ 2026-12-18.
