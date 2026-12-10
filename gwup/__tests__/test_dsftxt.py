from gwup import dsftxt

TXT = """A
800
DSF2TEXT
POLYGON_DEF lib/airport/markings/grass_runway/edge_marker.str
BEGIN_POLYGON 0 51.5 2
BEGIN_WINDING
POLYGON_POINT 23.0 50.0
POLYGON_POINT 23.1 50.1
END_WINDING
END_POLYGON
BEGIN_POLYGON 0 51 4
BEGIN_WINDING
POLYGON_POINT 23.0 50.0 23.0 50.0
POLYGON_POINT 23.1 50.1 23.1 50.1
END_WINDING
END_POLYGON
"""


def test_polygon_depth_and_point_coords():
    d = dsftxt.parse(TXT)
    a, b = d.polygons
    assert (a.depth, a.point_coords, a.param) == (2, [2, 2], "51.5")
    assert (b.depth, b.point_coords) == (4, [4, 4])
    assert b.rings[0][1] == (50.1, 23.1)
