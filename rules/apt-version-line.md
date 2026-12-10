# apt.dat line 2 is not the version line (WED: Unsupported version (Line 2))

severity: manual
keywords: unsupported version

Fix: Keep `I` on line 1 and `1200 ...` on line 2. `gwup check` reports this as `[apt-version-line]` (an ATC network header `1200` further down does not count).
