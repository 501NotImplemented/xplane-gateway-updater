from gwup import boundaries

DAT = """I
1200 test

1    768 0 0 XTST Test
130 Airport Boundary
111 50.000 30.000
111 50.000 30.010
111 50.010 30.010
113 50.010 30.000
99
"""


def test_rings_from_dat():
    rings = boundaries.rings_from_dat(DAT)
    assert len(rings) == 1 and len(rings[0]) == 4


def test_contains_and_distance():
    rings = boundaries.rings_from_dat(DAT)
    assert boundaries.contains(rings, 50.005, 30.005)
    assert not boundaries.contains(rings, 50.005, 30.02)
    d = boundaries._dist_to_rings_m(rings, 50.005, 30.02)
    assert 650 < d < 780          # 0.01 deg lon at 50N is ~716 m


def test_candidates_margin():
    rows = [{"AirportCode": "A", "Latitude": 50.0, "Longitude": 30.0},
            {"AirportCode": "B", "Latitude": 50.06, "Longitude": 30.0},
            {"AirportCode": "C", "Latitude": 50.0, "Longitude": 30.0, "Deprecated": 1}]
    got = boundaries.candidates((49.99, 29.99, 50.01, 30.01), 5000, airports=rows)
    assert [r["AirportCode"] for r in got] == ["A"]
    got = boundaries.candidates((49.99, 29.99, 50.01, 30.01), 6000, airports=rows)
    assert [r["AirportCode"] for r in got] == ["A", "B"]
