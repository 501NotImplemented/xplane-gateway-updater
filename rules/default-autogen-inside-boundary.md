# Autogen incursions: default autogen inside the airport boundary

severity: error
check: default_scenery
what: autogen_inside
min_m2: 50
edge_m: 6
exclusion: Objects + Facades
keywords: autogen incursion | autogen incursions | autogen housing | autogen object incursion | housing object incursion

Fix: The airport boundary does not remove anything at runtime: Laminar only cut its tiles along the boundaries that existed when the global scenery was built. A new airport or heliport, or a boundary moved since then, sits under default autogen. An Objects + Facades exclusion does NOT cut autogen by area: X-Plane 12 drops the whole autogen polygon when one of its vertices lies inside the zone, and nothing otherwise. So covering the reported spot is not enough: stretch one Objects + Facades zone from the spot to the nearest vertex of the autogen polygon that covers it (`default_scenery.read_default`, the polygon's POLYGON_POINTs), and tell the user how much default autogen goes with it.

Found on XUK0057 [H] Cherkasy Azot, declined three times for "Autogen incursions" (#112346, #112550, #113228). The pad lies inside `ind_low_broken_3.ags` (≈1 km2 over several windings). gwup missed it three times over: it read only the first winding of default .ags polygons, it assumed X-Plane suppresses autogen inside the boundary, and it modelled obj/fac zones as cutting by area. Vanilla sim test 2026-12-09: #113228's 12 zones over the pad left the default warehouse on it; one zone reaching a vertex 99 m away removed the whole polygon.
