# Draped roads and paths must run into the surface they meet, not stop at its edge

severity: warning
check: draped_join
reach_m: 6
depth_m: 0.3
max_width_m: 8
keywords: gap between roads | path does not reach | roads do not connect

Fix: Move the end of the road or path 1-2 m into the next draped polygon, taxiway or apron, deep enough that no corner of the end shows grass. Where two paths continue each other, also line up their side edges: no step between them. Skip it only where the imagery really shows a gap.

pavement-gap compares taxiways and aprons only; this one looks at the narrow ends of draped strips.

Found on XUK001Z (2026-12-17): the gravel drive ended on the edge of the dirt road, a tiled path ended 5 m short of the drive, and the next slab path sat 0.7 m to the side of it. The user moved all three by hand in WED.
