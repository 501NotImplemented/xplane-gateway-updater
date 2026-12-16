# Airport Boundary has too close (<30m) vertices

severity: error
check: boundary_close_vertices
min_m: 30
keywords: airport boundary has too close | too close (<#m) vertices

Fix: Merge the two corners into one, or move one of them along its edge until every pair of boundary vertices (not only neighbours) is at least 30 m apart.

WED validation checks every pair of vertices of the boundary, holes included, so two corners
on opposite sides of a narrow neck fail too.
