# Taxi routes cross without a shared node

severity: error
check: crossing_edges
keywords: crossing | not connected to its neighbor | crossing ATC routing lines

Fix: Split crossing routes at a shared node - taxi routes and service roads alike (a lead-in across a service road shares its node).
