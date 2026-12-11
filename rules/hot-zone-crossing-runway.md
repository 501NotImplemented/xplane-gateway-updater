# Runway taxi route crossing another runway must be marked active for it

severity: error
check: hot_zone_crossing_runway
keywords: crossing runway

Fix: Split the runway route a short way either side of the crossing (about 65-70 m from the intersection, outside the other runway's half-width plus 30 m) and give only those segments departure and arrival hot zones for both ends of the other runway. A zone that runs to the runway end leaves a loose hot segment (hot-zone-dead-end).

More: https://developer.x-plane.com/?article=atc-taxi-route-authoring
