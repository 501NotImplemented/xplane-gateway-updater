# Facade height not close to actual supported heights

severity: error
check: facade_height
tolerance_m: 0.6
keywords: facade height not close

Fix: Use a height the .fac has (its FLOOR h_4m / h_6m lines), e.g. flat_building_01: 4 or 6 m only.

Found on UKLJ 2026-12-18, XUK0063: WED validation warning.
