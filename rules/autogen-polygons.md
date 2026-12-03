# Autogen polygons may not be used with Gateway airports

severity: error
check: asset_forbidden
assets: lib/g10/autogen/* | *.agb | *.ags
keywords: autogen polygons may not be used

Fix: Remove autogen block/string polygons (.agb/.ags, lib/g10/autogen); airport .agp objects from lib/airport are fine.
