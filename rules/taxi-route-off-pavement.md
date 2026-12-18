# Taxi route leaves the pavement

severity: error
check: route_off_pavement
max_m: 3
slack_m: 1.5

Fix: Either the taxiway stops short (extend it 1-2 m into the runway or the next taxiway), or the route cuts a corner (put a node on the junction and on every bend of the centreline).

Found on UKLJ 2026-12-18: a connector ended 9 m before the runway. pavement-gap only looks at gaps up to 3 m and WED does not report it at all.
