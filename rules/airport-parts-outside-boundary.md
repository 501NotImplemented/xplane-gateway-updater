# Runways, taxiways, ramps/ramp starts, windsocks, beacons and airport objects should be completely inside the airport boundary

severity: error
check: airport_parts_outside_boundary
tolerance_m: 5
keywords: should be completely inside airport boundary | outside (or intersected by) the airport boundary

Fix: Extend the boundary around every runway, pavement, ramp start, windsock, beacon and sign.
