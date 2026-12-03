# WED validation error: airport contains short (<20 m) taxi-route segments

severity: error
check: short_taxi_segments
min_m: 20
keywords: short (<#m) taxi-route segments | short taxi-route segments

Fix: Merge nodes so every route segment between ends/junctions is at least 20 m.

More: https://developer.x-plane.com/?article=atc-taxi-route-authoring
