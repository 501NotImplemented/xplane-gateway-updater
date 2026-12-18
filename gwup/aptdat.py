"""apt.dat 1200 reader with a semantic summary used for diffs, overlays and checks.

The file is kept as raw lines; this module only interprets them. Editing is done on
the text itself (by hand or by other gwup commands), so nothing is lost on round-trip.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

NODE_CODES = {"111", "112", "113", "114", "115", "116"}
CHAIN_HEADERS = {"110": "pavement", "120": "line", "130": "boundary"}
SURFACES = {
    "1": "asphalt", "2": "concrete", "3": "grass", "4": "dirt", "5": "gravel",
    "12": "dry lakebed", "13": "water", "14": "snow/ice", "15": "transparent",
}
EARTH_M = 6371008.8


def surface_name(code: str) -> str:
    c = code.strip()
    if c in SURFACES:
        return SURFACES[c]
    try:
        n = int(c)
    except ValueError:
        return c
    if 20 <= n <= 38:
        return "asphalt"
    if 50 <= n <= 57:
        return "concrete"
    return c


@dataclass
class Chain:
    """A pavement (110), linear feature (120) or boundary (130) with its node rings."""
    kind: str
    header: list[str]
    rings: list[list[tuple[float, float]]] = field(default_factory=list)  # (lat, lon)
    closed: list[bool] = field(default_factory=list)
    line_no: int = 0

    @property
    def name(self) -> str:
        if self.kind == "pavement":
            return " ".join(self.header[4:]).strip()
        return " ".join(self.header[1:]).strip()

    @property
    def surface(self) -> str:
        return surface_name(self.header[1]) if self.kind == "pavement" and len(self.header) > 1 else ""

    def area_m2(self) -> float:
        if not self.rings:
            return 0.0
        total = ring_area_m2(self.rings[0])
        for hole in self.rings[1:]:
            total -= ring_area_m2(hole)
        return max(total, 0.0)

    def length_m(self) -> float:
        return sum(polyline_length_m(r, c) for r, c in zip(self.rings, self.closed))

    def centroid(self) -> tuple[float, float]:
        pts = [p for r in self.rings[:1] for p in r]
        if not pts:
            return (0.0, 0.0)
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


@dataclass
class Airport:
    icao: str = ""
    name: str = ""
    elevation_ft: int = 0
    header_code: str = "1"
    meta: dict[str, str] = field(default_factory=dict)
    runways: list[dict] = field(default_factory=list)
    helipads: list[dict] = field(default_factory=list)
    chains: list[Chain] = field(default_factory=list)
    signs: list[dict] = field(default_factory=list)
    windsocks: list[dict] = field(default_factory=list)
    beacons: list[dict] = field(default_factory=list)
    lights: list[dict] = field(default_factory=list)
    viewpoints: list[dict] = field(default_factory=list)
    startups: list[dict] = field(default_factory=list)
    freqs: list[dict] = field(default_factory=list)
    taxi_nodes: dict[str, dict] = field(default_factory=dict)
    taxi_edges: list[dict] = field(default_factory=list)
    truck_parkings: list[dict] = field(default_factory=list)
    truck_dests: list[dict] = field(default_factory=list)
    flows: list[str] = field(default_factory=list)
    unknown_codes: dict[str, int] = field(default_factory=dict)

    @property
    def pavements(self) -> list[Chain]:
        return [c for c in self.chains if c.kind == "pavement"]

    @property
    def lines(self) -> list[Chain]:
        return [c for c in self.chains if c.kind == "line"]

    @property
    def boundaries(self) -> list[Chain]:
        return [c for c in self.chains if c.kind == "boundary"]

    def all_points(self) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        for r in self.runways:
            pts += [r["ends"][0]["pos"], r["ends"][1]["pos"]]
        for c in self.chains:
            for ring in c.rings:
                pts += ring
        for coll in (self.helipads, self.signs, self.windsocks, self.beacons, self.startups):
            pts += [x["pos"] for x in coll]
        pts += [n["pos"] for n in self.taxi_nodes.values()]
        return pts


def _f(tok: str) -> float:
    return float(tok)


VERSION_RE = re.compile(r"^(1200|1100|1000|850|810)\b")


def version_line_problem(text: str) -> str | None:
    """WED and X-Plane read the format version from line 2 only ('Unsupported version (Line 2)').
    A '1200' further down (the ATC network header) does not count. None when line 2 is fine."""
    lines = text.splitlines()
    if not lines or lines[0].strip() not in ("I", "A"):
        return "line 1 must be 'I' (or 'A')"
    if len(lines) < 2 or not VERSION_RE.match(lines[1].strip()):
        got = lines[1].strip()[:40] if len(lines) > 1 else "<missing>"
        return f"line 2 must be the version line '1200 ...', found {got!r} (WED: 'Unsupported version (Line 2)')"
    if not lines[1].strip().startswith("1200"):
        return f"version {lines[1].split()[0]} - the Gateway needs apt.dat 1200"
    return None


def parse(text: str) -> list[Airport]:
    airports: list[Airport] = []
    cur: Airport | None = None
    chain: Chain | None = None
    ring: list[tuple[float, float]] | None = None
    for no, raw in enumerate(text.splitlines(), 1):
        t = raw.split()
        if not t:
            continue
        code = t[0]
        if code in ("1", "16", "17"):
            cur = Airport(icao=t[4] if len(t) > 4 else "", name=" ".join(t[5:]),
                          elevation_ft=int(float(t[1])), header_code=code)
            airports.append(cur)
            chain = ring = None
            continue
        if cur is None or code in ("I", "A", "99") or code.isalpha():
            continue
        if code in NODE_CODES and chain is not None:
            if ring is None:
                ring = []
                chain.rings.append(ring)
                chain.closed.append(False)
            ring.append((_f(t[1]), _f(t[2])))
            if code in ("113", "114"):
                chain.closed[-1] = True
                ring = None
            elif code in ("115", "116"):
                ring = None
            continue
        chain = ring = None
        if code in CHAIN_HEADERS:
            chain = Chain(kind=CHAIN_HEADERS[code], header=t, line_no=no)
            cur.chains.append(chain)
        elif code == "1302":
            cur.meta[t[1]] = " ".join(t[2:])
        elif code == "100":
            cur.runways.append({
                "kind": "land", "width": _f(t[1]), "surface": surface_name(t[2]), "line_no": no,
                "edge_lights": int(_f(t[6])),
                "ends": [
                    {"name": t[8], "pos": (_f(t[9]), _f(t[10])), "displaced": _f(t[11]), "blast": _f(t[12]),
                     "approach": int(_f(t[14])), "reil": int(_f(t[16]))},
                    {"name": t[17], "pos": (_f(t[18]), _f(t[19])), "displaced": _f(t[20]), "blast": _f(t[21]),
                     "approach": int(_f((t + ["0"] * 26)[23])), "reil": int(_f((t + ["0"] * 26)[25]))},
                ]})
        elif code == "101":
            cur.runways.append({
                "kind": "water", "width": _f(t[1]), "surface": "water", "line_no": no,
                "ends": [{"name": t[3], "pos": (_f(t[4]), _f(t[5])), "displaced": 0, "blast": 0},
                         {"name": t[6], "pos": (_f(t[7]), _f(t[8])), "displaced": 0, "blast": 0}]})
        elif code == "102":
            cur.helipads.append({"name": t[1], "pos": (_f(t[2]), _f(t[3])), "heading": _f(t[4]),
                                 "length": _f(t[5]), "width": _f(t[6]), "surface": surface_name(t[7])})
        elif code == "20":
            cur.signs.append({"pos": (_f(t[1]), _f(t[2])), "heading": _f(t[3]), "size": t[5],
                              "text": " ".join(t[6:])})
        elif code == "19":
            cur.windsocks.append({"pos": (_f(t[1]), _f(t[2])), "lit": t[3], "name": " ".join(t[4:])})
        elif code == "18":
            cur.beacons.append({"pos": (_f(t[1]), _f(t[2])), "type": t[3], "name": " ".join(t[4:])})
        elif code == "21":
            cur.lights.append({"pos": (_f(t[1]), _f(t[2])), "type": t[3], "heading": _f(t[4]),
                               "runway": t[6] if len(t) > 6 else ""})
        elif code == "14":
            cur.viewpoints.append({"pos": (_f(t[1]), _f(t[2])), "height": _f(t[3]), "name": " ".join(t[5:])})
        elif code in ("1300", "15"):
            if code == "1300":
                cur.startups.append({"pos": (_f(t[1]), _f(t[2])), "heading": _f(t[3]), "type": t[4],
                                     "classes": t[5], "name": " ".join(t[6:])})
            else:
                cur.startups.append({"pos": (_f(t[1]), _f(t[2])), "heading": _f(t[3]), "type": "legacy",
                                     "classes": "", "name": " ".join(t[4:])})
        elif code == "1301" and cur.startups:
            cur.startups[-1]["meta"] = " ".join(t[1:])
        elif code in {"50", "51", "52", "53", "54", "55", "56",
                      "1050", "1051", "1052", "1053", "1054", "1055", "1056"}:
            cur.freqs.append({"code": code, "mhz": t[1], "name": " ".join(t[2:])})
        elif code == "1201":
            cur.taxi_nodes[t[4]] = {"pos": (_f(t[1]), _f(t[2])), "usage": t[3],
                                    "name": " ".join(t[5:])}
        elif code == "1202":
            cur.taxi_edges.append({"a": t[1], "b": t[2], "dir": t[3], "type": t[4] if len(t) > 4 else "",
                                   "name": " ".join(t[5:]), "zones": []})
        elif code == "1204" and cur.taxi_edges:
            cur.taxi_edges[-1]["zones"].append((t[1], t[2] if len(t) > 2 else ""))
        elif code == "1206":
            cur.taxi_edges.append({"a": t[1], "b": t[2], "dir": t[3], "type": "ground",
                                   "name": "", "zones": []})
        elif code == "1400":
            cur.truck_parkings.append({"pos": (_f(t[1]), _f(t[2])), "type": t[4], "name": " ".join(t[6:])})
        elif code == "1401":
            cur.truck_dests.append({"pos": (_f(t[1]), _f(t[2])), "name": " ".join(t[5:])})
        elif code in {"1000", "1001", "1002", "1003", "1004", "1100", "1101", "1110"}:
            cur.flows.append(" ".join(t))
        elif code in {"1200", "1203", "1205"}:
            pass
        else:
            cur.unknown_codes[code] = cur.unknown_codes.get(code, 0) + 1
    return airports


def load(path: Path) -> Airport:
    apts = parse(Path(path).read_text(encoding="utf-8", errors="replace"))
    if not apts:
        raise ValueError(f"no airport in {path}")
    return apts[0]


# --- geometry helpers ---------------------------------------------------------------

def to_xy(lat: float, lon: float, lat0: float, lon0: float) -> tuple[float, float]:
    x = math.radians(lon - lon0) * EARTH_M * math.cos(math.radians(lat0))
    y = math.radians(lat - lat0) * EARTH_M
    return x, y


def dist_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    x, y = to_xy(b[0], b[1], a[0], a[1])
    return math.hypot(x, y)


def ring_area_m2(ring: list[tuple[float, float]]) -> float:
    if len(ring) < 3:
        return 0.0
    lat0, lon0 = ring[0]
    pts = [to_xy(la, lo, lat0, lon0) for la, lo in ring]
    s = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def polyline_length_m(ring: list[tuple[float, float]], closed: bool) -> float:
    pts = ring + ring[:1] if closed and ring else ring
    return sum(dist_m(a, b) for a, b in zip(pts, pts[1:]))


def bbox(points: list[tuple[float, float]], margin_m: float = 0.0) -> tuple[float, float, float, float]:
    """(south, west, north, east) with an optional margin in metres."""
    la = [p[0] for p in points]
    lo = [p[1] for p in points]
    s, n, w, e = min(la), max(la), min(lo), max(lo)
    dlat = math.degrees(margin_m / EARTH_M)
    dlon = math.degrees(margin_m / (EARTH_M * math.cos(math.radians((s + n) / 2))))
    return s - dlat, w - dlon, n + dlat, e + dlon
