# Ground routes exist without ground-vehicle parking locations

severity: warning
check: feature_count
what: truck_parkings
min: 1
only_if: ground_routes
keywords: ground vehicles without ground routes | ground routes without | ground routes are present without ground vehicles

Fix: Add truck parkings for the service roads, or remove the unused ground routes.

More: https://forums.x-plane.org/index.php?/forums/topic/134591-howto-draw-atc-taxi-and-ground-vehicle-networks/
