# Quality control issues drawing taxiways / draped polygons: jagged outlines

severity: warning
check: jagged_outlines
keywords: jagged | sharp edges | too many nodes

Fix: Redraw pavement and draped polygons with straight edges, few nodes and fillets at joins; no spikes or zigzags from tracing pixels. Let neighbouring polygons overlap instead of leaving slivers.
