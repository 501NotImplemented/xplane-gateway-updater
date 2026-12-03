"""Geometry helpers in a local metric frame, shared by the rule checks."""
from __future__ import annotations

import math

from .. import aptdat

# Aircraft size classes used by apt.dat 1300/1301 (ICAO code letters): wingspan, length (m).
SIZE = {"A": (15, 12), "B": (24, 20), "C": (36, 40), "D": (52, 55), "E": (65, 70), "F": (80, 76)}


# --- geometry in a local metric frame -------------------------------------------------

class Frame:
    def __init__(self, lat0: float, lon0: float):
        self.lat0, self.lon0 = lat0, lon0

    def xy(self, p):
        return aptdat.to_xy(p[0], p[1], self.lat0, self.lon0)


def _inside(pt, poly) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-15) + x1:
            inside = not inside
    return inside


def _seg_dist(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy or 1e-12
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1])


def _ring_dist(p, ring) -> float:
    return min(_seg_dist(p, a, b) for a, b in zip(ring, ring[1:] + ring[:1]))


def _segs_cross(a, b, c, d) -> bool:
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (o(a, b, c) > 0) != (o(a, b, d) > 0) and (o(c, d, a) > 0) != (o(c, d, b) > 0)


def _seg_hits_poly(a, b, poly) -> bool:
    if _inside(a, poly) or _inside(b, poly):
        return True
    return any(_segs_cross(a, b, p, q) for p, q in zip(poly, poly[1:] + poly[:1]))


def _runway_rect(fr: Frame, rw: dict, extra_w: float = 0.0, shrink_w: float = 0.0):
    a, b = fr.xy(rw["ends"][0]["pos"]), fr.xy(rw["ends"][1]["pos"])
    L = math.hypot(b[0] - a[0], b[1] - a[1]) or 1
    ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    hw = rw["width"] / 2 + extra_w - shrink_w
    nx, ny = -uy * hw, ux * hw
    return [(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)]


def _ramp_box(fr: Frame, s: dict, shrink: float = 1.0):
    """Approximate ramp-start footprint: wingspan x length, extending back from the position."""
    size = (s.get("meta") or "").split()[:1]
    ws, ln = SIZE.get(size[0] if size else "", SIZE["C"])
    ws, ln = ws * shrink, ln * shrink
    x, y = fr.xy(s["pos"])
    h = math.radians(s["heading"])
    fx, fy = math.sin(h), math.cos(h)          # forward (nose) direction
    rx, ry = fy, -fx                            # right wing
    front, back = 2.0 * shrink, ln - 2.0 * shrink
    pts = []
    for f, r in ((front, ws / 2), (front, -ws / 2), (-back, -ws / 2), (-back, ws / 2)):
        pts.append((x + fx * f + rx * r, y + fy * f + ry * r))
    return pts


def _polys_overlap(p, q) -> bool:
    """Separating-axis test for two convex polygons."""
    for poly in (p, q):
        for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
            ax, ay = y1 - y2, x2 - x1
            pa = [ax * x + ay * y for x, y in p]
            pb = [ax * x + ay * y for x, y in q]
            if max(pa) <= min(pb) or max(pb) <= min(pa):
                return False
    return True



def _boundary_xy(ctx):
    return [[ctx.fr.xy(p) for p in c.rings[0]] for c in ctx.apt.boundaries if c.rings and len(c.rings[0]) >= 3]


def _outside(ctx, p, tol):
    pt = ctx.fr.xy(p)
    return not any(_inside(pt, r) or _ring_dist(pt, r) <= tol for r in ctx.bnd)



def _taxi_segments(ctx, ground=False):
    segs = []
    for e in ctx.apt.taxi_edges:
        if (e["type"] == "ground") != ground:
            continue
        a, b = ctx.apt.taxi_nodes.get(e["a"]), ctx.apt.taxi_nodes.get(e["b"])
        if a and b:
            segs.append((e, ctx.fr.xy(a["pos"]), ctx.fr.xy(b["pos"])))
    return segs



def _principal_angle(ring_xy) -> float:
    """Direction (deg from north, 0..180) of the longest edges, weighted by length."""
    sx = sy = 0.0
    for (x1, y1), (x2, y2) in zip(ring_xy, ring_xy[1:] + ring_xy[:1]):
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy)
        if L == 0:
            continue
        ang = math.atan2(dx, dy) * 2   # doubled so opposite directions add up
        sx += L * math.cos(ang)
        sy += L * math.sin(ang)
    return (math.degrees(math.atan2(sy, sx)) / 2) % 180

