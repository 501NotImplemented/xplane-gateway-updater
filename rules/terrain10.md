# lib/g10/terrain10 assets have been replaced by better options in lib/airport/ground/

severity: error
check: asset_forbidden
assets: lib/g10/terrain10/*
instead: lib/airport/ground/terrain/...
keywords: terrain10 | terrain# assets have been replaced | terrain# polygons have been replaced

Fix: Use assets from lib/airport/ground/ (or delete completely if the XP12 mesh no longer needs them).
