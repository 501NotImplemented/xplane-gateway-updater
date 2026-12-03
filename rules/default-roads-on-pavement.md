# Default road network on pavement, runway or buildings

severity: warning
check: default_scenery
what: roads_on_built
min_m2: 50
exclusion: Roads
keywords: road network incursion | road-network incursion | railway line incursion | road is crossing runway

Fix: Add a 'Roads' exclusion zone where default roads cross the airport, and redraw needed service roads with the road network tool.
