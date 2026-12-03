# Use of large 'lib/airport/ground/terrain/' polygons should be avoided

severity: warning
check: polygon_area_max
assets: lib/airport/ground/terrain/*
max_ha: 10
keywords: large 'lib/airport/ground/terrain/' polygons | large terrain polygon

Fix: Rely on the airport boundary for airport terrain; keep terrain polygons small.
