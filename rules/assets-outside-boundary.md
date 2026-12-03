# Assets (forests/objects/facades/roads/draped polygons/exclusions/AI networks) placed outside the airport boundary

severity: error
check: assets_outside_boundary
tolerance_m: 10
keywords: placed outside airport boundary | outside the airport boundary | too far from airport boundary | far outside the airport boundary | extends too far from airport boundary

Fix: Keep everything inside the single airport boundary, or extend the boundary where imagery justifies it. Do not delete assets of the previous version just to satisfy this rule - ask the artist.
