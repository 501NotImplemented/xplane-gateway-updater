# Autogen trees are appearing on the airport (default forest inside the boundary)

severity: warning
check: default_scenery
what: forest_inside
min_m2: 300
edge_m: 6
exclusion: Forests
keywords: autogen trees are appearing on airport | trees are appearing on airport | appearing on airport perimeter

Fix: Where imagery shows open ground, add a 'Forests' exclusion zone; where real trees stand inside the boundary, leave them or move the boundary to the airport edge.
