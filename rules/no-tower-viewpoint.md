# Airport has no tower viewpoint

severity: error
check: feature_count
what: viewpoints
min: 1
only_if: runways

Fix: Always add a tower viewpoint (apt.dat row 14): in the cab of the control tower, or without one on the roof of the command post / main building facing the runway, at eye height above the ground (roof + 2-4 m).

Found on UKLJ 2026-12-18, the user: "always set the tower viewpoint".
