# Parked aircraft and vehicles overlapping each other

severity: error
check: objects_overlap
keywords: overlapping objects | objects overlap | vehicles overlap | aircraft overlap | clipping

Fix: Place by the model's real footprint, not by a point: static aircraft have their origin at the nose gear (the body extends 15-50 m behind it), vehicles are 5-12 m long. `gwup overlay` draws every model's outline (yellow) on the sheet; move or rotate until no outlines cross and each outline covers its vehicle/aircraft on the imagery.
