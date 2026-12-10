# Taxiways and aprons must overlap the runway or the pavement they join: no gap between them

severity: error
check: pavement_gap
max_gap_m: 3
min_overlap_m2: 1
min_gap_m: 0.05
keywords: gap between taxiway | taxiway does not connect | not connected to the runway

Fix: Overlap every join by about 1-2 m (taxiway into the runway, apron into the taxiway). An edge drawn exactly along the other edge still leaves a hairline of terrain in WED and in the sim. Keep the overlap under 5 m into a runway (taxiway-runway-overlap).

Edges snapped onto each other (shared nodes, as WED snaps them) pass; only a real gap is an error.

Found by the user on XUK0069 (2026-12-10): the gravel apron ended on the runway edge line and WED showed a thin strip of grass between them.
