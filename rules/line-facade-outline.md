# Arched or quonset hangar facade drawn around the building

severity: error
check: line_facade_outline
keywords: facade is not drawn correctly | hangar facade

Fix: Arched/quonset hangars (and garage rows) are line facades: draw the hangar's centreline (2 points, gable to gable); the span comes from the asset (uni_16m, uni_20m...). Use a closed facade (flat_building, hangars/flat, White_*) for a rectangular building.
