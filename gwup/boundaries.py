"""Which Gateway airports cover an area: their airport boundaries (apt.dat 130) from the
recommended Gateway version.

For other tools that must keep out of Gateway airports (VFR landmark packs, custom scenery that
should not overlap a Gateway layout). They call this module or `gwup boundaries --json` instead of
reading gwup's cache files, whose format may change.

The airport list (`/apiv1/airports`, refreshed weekly) gives only a reference point per airport,
so airports whose point lies within `margin_m` of the area are candidates; their recommended
version is downloaded once (cached by scenery id) and its boundary read. Airports without a
recommended version (awaiting scenery, all versions declined) are listed with `rings: []`.
Bezier boundary nodes are taken as their vertices (control points ignored): good to a few metres.
"""
from __future__ import annotations

import math
import sys

from . import aptdat, gateway, newapt

M_PER_DEG_LAT = 111132.0


def _expand(bbox: tuple[float, float, float, float], margin_m: float) -> tuple[float, float, float, float]:
    s, w, n, e = bbox
    dlat = margin_m / M_PER_DEG_LAT
    dlon = margin_m / (111320.0 * max(math.cos(math.radians((s + n) / 2)), 0.01))
    return s - dlat, w - dlon, n + dlat, e + dlon


def candidates(bbox: tuple[float, float, float, float], margin_m: float = 5000.0,
               airports: list[dict] | None = None) -> list[dict]:
    """Gateway airport-list rows whose reference point lies in bbox (s, w, n, e) grown by margin_m."""
    s, w, n, e = _expand(bbox, margin_m)
    rows = airports if airports is not None else newapt._gateway_airports()
    return [a for a in rows
            if a.get("Latitude") is not None and not a.get("Deprecated")
            and s <= a["Latitude"] <= n and w <= a["Longitude"] <= e]


def rings_from_dat(text: str) -> list[list[tuple[float, float]]]:
    """All boundary rings (lat, lon) of the airport(s) in an apt.dat text."""
    out: list[list[tuple[float, float]]] = []
    for apt in aptdat.parse(text):
        for b in apt.boundaries:
            out += [list(r) for r in b.rings if len(r) >= 3]
    return out


def contains(rings: list[list[tuple[float, float]]], lat: float, lon: float) -> bool:
    """Even-odd point-in-polygon over all rings (holes are rings too)."""
    inside = False
    for ring in rings:
        j = len(ring) - 1
        for i in range(len(ring)):
            (yi, xi), (yj, xj) = ring[i], ring[j]
            if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
    return inside


def _dist_to_rings_m(rings, lat: float, lon: float) -> float:
    kx = 111320.0 * math.cos(math.radians(lat))
    best = math.inf
    for ring in rings:
        pts = [((p[1] - lon) * kx, (p[0] - lat) * M_PER_DEG_LAT) for p in ring]
        for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
            dx, dy = bx - ax, by - ay
            t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
            best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def query(bbox: tuple[float, float, float, float], margin_m: float = 5000.0,
          point: tuple[float, float] | None = None, verbose: bool = True) -> list[dict]:
    """Gateway airports around bbox with their boundary rings.

    With `point` (lat, lon) each row also gets `inside` and `distance_m` (0 inside)."""
    rows = []
    for a in sorted(candidates(bbox, margin_m), key=lambda r: r["AirportCode"]):
        sid = a.get("RecommendedSceneryId")
        rings: list[list[tuple[float, float]]] = []
        if sid:
            files = gateway.scenery_files(sid)
            dat = next((p for n, p in files.items() if n.lower().endswith(".dat")), None)
            if dat is not None:
                rings = rings_from_dat(dat.read_text(encoding="utf-8", errors="replace"))
            if verbose:
                print(f"  {a['AirportCode']}: scenery {sid}, {len(rings)} boundary ring(s)", file=sys.stderr)
        row = {"id": a["AirportCode"], "name": a.get("AirportName"), "status": a.get("Status"),
               "scenery_id": sid, "lat": a["Latitude"], "lon": a["Longitude"],
               "rings": [[[round(p[0], 8), round(p[1], 8)] for p in r] for r in rings]}
        if point is not None:
            ins = bool(rings) and contains(rings, *point)
            row["inside"] = ins
            row["distance_m"] = 0.0 if ins else (round(_dist_to_rings_m(rings, *point), 1) if rings else None)
        rows.append(row)
    return rows
