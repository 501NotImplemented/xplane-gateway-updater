# The library path is a deprecated or private X-Plane resource and cannot be used in global airports

severity: error
check: library_status
keywords: deprecated or private x-plane resource | is deprecated | deprecated resource

Fix: Use only public paths from the Laminar library (gwup lib "<words>" finds them).
