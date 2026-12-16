# Taxiway texture heading has not been set

severity: warning
check: texture_heading
min_deg: 15
split_m: 200
keywords: texture heading has not been set | texture headings has not been set

Fix: Set the texture heading along the slabs/axis of each taxiway and apron; split a pavement where its direction changes (pieces overlap by 2 m), or substitute a plain texture.

Covers concrete (surface 2), patterned asphalt/concrete (20-38, 50-57) and draped
`lib/airport/ground/pavement/*.pol` (not `plain.pol`). Any value is compared with the edges, not only 0.
Headings 90 degrees apart pass: look at the slab joints on imagery to choose between them.
