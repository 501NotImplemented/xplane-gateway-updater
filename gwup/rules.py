"""Local checks for the reasons Scenery Gateway moderators most often give when they
decline a submission (see docs/moderator-rules.md for the analysis behind them).

Each automatic rule returns findings; `check.run` merges them into its report. Rules that
need a human eye (or the simulator) are listed in MANUAL and printed by `gwup rules` and
in REVIEW.md, so they are walked through before every upload.

Severity: "error" = moderators decline for it; "warning" = often flagged, look and decide.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from . import aptdat

# Aircraft size classes used by apt.dat 1300/1301 (ICAO code letters): wingspan, length (m).
SIZE = {"A": (15, 12), "B": (24, 20), "C": (36, 40), "D": (52, 55), "E": (65, 70), "F": (80, 76)}


@dataclass
class Rule:
    id: str
    severity: str
    title: str          # moderator's own wording (paraphrased)
    fix: str            # what to do instead
    fn: Callable | None = None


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


# --- automatic rules ------------------------------------------------------------------

def r_seed_boundary(ctx):
    """New airports start with a placeholder rectangle; it must be traced on imagery."""
    meta = ctx.meta or {}
    seed = meta.get("seed_boundary")
    if not meta.get("new_airport") or not seed:
        return []
    seed_pts = [tuple(float(x) for x in l.split()[1:3]) for l in seed.splitlines() if l[:3] in ("111", "113")]
    for c in ctx.apt.boundaries:
        if c.rings and len(c.rings[0]) == len(seed_pts) and all(
                aptdat.dist_m(a, b) < 1 for a, b in zip(c.rings[0], seed_pts)):
            return ["the airport boundary is still the seed rectangle - trace it along the airport "
                    "perimeter on ESRI imagery"]
    return []


def r_multiple_boundaries(ctx):
    n = len(ctx.apt.boundaries)
    return [f"airport has {n} boundaries (130); keep exactly one"] if n > 1 else []


def r_derive_recommended(ctx):
    meta = ctx.meta or {}
    rec = (meta.get("airport") or {}).get("recommendedSceneryId") or meta.get("recommended_scenery_id")
    par = meta.get("parent_scenery_id")
    if rec and par and int(rec) != int(par):
        return [f"work is based on #{par}, but the recommended submission is #{rec}"]
    return []


def r_ramp_airlines(ctx):
    out = []
    for s in ctx.apt.startups:
        t = (s.get("meta") or "").split()
        airlines = t[2:] if len(t) > 2 else []
        if len(airlines) > 3:
            out.append(f"ramp start '{s['name']}' has {len(airlines)} airlines (max 3)")
    return out


def r_terrain10(ctx):
    bad = sorted(a for a in ctx.dsf.assets() if a.startswith("lib/g10/terrain10"))
    return [f"{a} - use lib/airport/ground/terrain/... instead (or delete)" for a in bad]


def _boundary_xy(ctx):
    return [[ctx.fr.xy(p) for p in c.rings[0]] for c in ctx.apt.boundaries if c.rings and len(c.rings[0]) >= 3]


def _outside(ctx, p, tol):
    pt = ctx.fr.xy(p)
    return not any(_inside(pt, r) or _ring_dist(pt, r) <= tol for r in ctx.bnd)


def r_assets_outside_boundary(ctx):
    if not ctx.bnd:
        return []
    out = []
    objs = [o for o in ctx.dsf.objects if _outside(ctx, o.pos, 10)]
    if objs:
        out.append(f"{len(objs)} object(s) outside the boundary, e.g. {objs[0].asset} at "
                   f"{objs[0].lat:.6f},{objs[0].lon:.6f}")
    polys = [p for p in ctx.dsf.polygons
             if any(_outside(ctx, pt, 10) for r in p.rings for pt in r)]
    if polys:
        out.append(f"{len(polys)} polygon(s)/facade(s)/forest(s)/line(s) reach outside the boundary, e.g. "
                   f"{polys[0].asset}")
    if any(_outside(ctx, p, 10) for p in ctx.dsf.network_points):
        out.append("road network reaches outside the boundary")
    for typ, (w, s, e, n) in ctx.dsf.exclusion_boxes():
        corners = [(s, w), (s, e), (n, e), (n, w)]
        if all(_outside(ctx, c, 50) for c in corners):
            out.append(f"exclusion zone ({typ}) lies outside the boundary")
            break
    nodes = [n for n in ctx.apt.taxi_nodes.values() if _outside(ctx, n["pos"], 5)]
    if nodes:
        out.append(f"{len(nodes)} ATC/ground route node(s) outside the boundary")
    hps = [h for h in ctx.apt.helipads if _outside(ctx, h["pos"], 5)]
    if hps:
        out.append(f"helipad(s) outside the boundary: {[h['name'] for h in hps]}")
    return out


def r_road_exclusions(ctx):
    pts = ctx.dsf.network_points
    if not pts:
        return []
    boxes = [b for _, b in ctx.dsf.exclusion_boxes("net")]
    bad = [p for p in pts if (not ctx.bnd or not _outside(ctx, p, 0))
           and not any(w <= p[1] <= e and s <= p[0] <= n for w, s, e, n in boxes)]
    return [f"{len(bad)} road-network point(s) inside the boundary are not covered by a road "
            f"exclusion (sim/exclude_net)"] if bad else []


def r_taxiway_overlaps_runway(ctx):
    out = []
    rects = [(rw, _runway_rect(ctx.fr, rw, shrink_w=5.0)) for rw in ctx.apt.runways if rw["kind"] == "land"]
    for c in ctx.apt.pavements:
        for rw, rect in rects:
            deep = [p for ring in c.rings for p in ring if _inside(ctx.fr.xy(p), rect)]
            if len(deep) >= 3:
                out.append(f"pavement '{c.name or '(unnamed)'}' (line {c.line_no}) has {len(deep)} node(s) "
                           f"more than 5 m inside runway {rw['ends'][0]['name']}/{rw['ends'][1]['name']}")
    return out


def r_objects_on_runway(ctx):
    out = []
    for rw in ctx.apt.runways:
        if rw["kind"] != "land":
            continue
        rect = _runway_rect(ctx.fr, rw, shrink_w=1.0)
        flat = ("/lights/", "/signs/", "/terrain_FX/", "/markings/", "/ground/", "/decals/")
        hits = [o for o in ctx.dsf.objects if _inside(ctx.fr.xy(o.pos), rect)
                and not any(k in o.asset for k in flat)]
        if hits:
            out.append(f"{len(hits)} object(s) on/next to runway {rw['ends'][0]['name']}/"
                       f"{rw['ends'][1]['name']}, e.g. {hits[0].asset} at {hits[0].lat:.6f},{hits[0].lon:.6f}")
    return out


def _taxi_segments(ctx, ground=False):
    segs = []
    for e in ctx.apt.taxi_edges:
        if (e["type"] == "ground") != ground:
            continue
        a, b = ctx.apt.taxi_nodes.get(e["a"]), ctx.apt.taxi_nodes.get(e["b"])
        if a and b:
            segs.append((e, ctx.fr.xy(a["pos"]), ctx.fr.xy(b["pos"])))
    return segs


def r_ramp_not_serviced(ctx):
    segs = [s for s in _taxi_segments(ctx) if s[0]["type"] != "runway"]
    if not segs or not ctx.apt.startups:
        return []
    far = []
    for s in ctx.apt.startups:
        size = (s.get("meta") or "C").split()[:1] or ["C"]
        ws, ln = SIZE.get(size[0], SIZE["C"])
        p = ctx.fr.xy(s["pos"])
        d = min(_seg_dist(p, a, b) for _, a, b in segs)
        if d > max(40.0, 1.5 * max(ws, ln)):
            far.append(f"{s['name']} ({d:.0f} m)")
    return [f"{len(far)} ramp start(s) far from any taxi route: {', '.join(far[:8])}"] if far else []


def r_ramp_overlap(ctx):
    boxes = [(s, _ramp_box(ctx.fr, s, 0.85)) for s in ctx.apt.startups if s["type"] != "legacy"]
    pairs = []
    for i, (a, pa) in enumerate(boxes):
        for b, pb in boxes[i + 1:]:
            if aptdat.dist_m(a["pos"], b["pos"]) < 150 and _polys_overlap(pa, pb):
                pairs.append(f"{a['name']}/{b['name']}")
    return [f"{len(pairs)} overlapping ramp start pair(s): {', '.join(pairs[:8])}"] if pairs else []


def r_network_through_ramp(ctx):
    segs = _taxi_segments(ctx)
    if not segs:
        return []
    bad = []
    for s in ctx.apt.startups:
        box = _ramp_box(ctx.fr, s, 0.6)
        if any(_seg_hits_poly(a, b, box) for _, a, b in segs):
            bad.append(s["name"])
    return [f"taxi route passes through/joins ramp start(s): {', '.join(bad[:10])}"
            + (" ..." if len(bad) > 10 else "")] if bad else []


def r_truck_parking(ctx):
    segs = _taxi_segments(ctx, ground=True)
    pts = [("parking", p) for p in ctx.apt.truck_parkings] + [("destination", p) for p in ctx.apt.truck_dests]
    if not pts:
        return []
    if not segs:
        return [f"{len(pts)} ground-truck parking/destination(s) but no ground-route (service road) network"]
    out = []
    for kind, p in pts:
        xy = ctx.fr.xy(p["pos"])
        d = min(_seg_dist(xy, a, b) for _, a, b in segs)
        if d > 30:
            out.append(f"truck {kind} '{p['name']}' is {d:.0f} m from the ground-route network")
        elif d < 1.0:
            out.append(f"truck {kind} '{p['name']}' sits directly on the ground-route network")
    return out


def r_forest_on_pavement(ctx):
    # (outer, holes) of every pavement and runway
    hard = [([ctx.fr.xy(p) for p in c.rings[0]], [[ctx.fr.xy(p) for p in h] for h in c.rings[1:]])
            for c in ctx.apt.pavements if c.rings and len(c.rings[0]) >= 3]
    hard += [(_runway_rect(ctx.fr, rw), []) for rw in ctx.apt.runways if rw["kind"] == "land"]

    def on_hard(p):
        return any(_inside(p, o) and not any(_inside(p, h) for h in hs) for o, hs in hard)
    out = []
    for f in ctx.dsf.polygons:
        if f.kind != "for" or not f.rings:
            continue
        try:
            mode = int(f.param) // 256      # 0 area fill, 1 tree line, 2 individual trees
        except ValueError:
            mode = 0
        rings = [[ctx.fr.xy(p) for p in r] for r in f.rings]
        hit = None
        # every tree point / outline node on pavement
        for ll in (pt for r in f.rings for pt in r):
            if on_hard(ctx.fr.xy(ll)):
                hit = ll
                break
        if hit is None and mode == 0 and len(rings[0]) >= 3:
            # area forest covering a pavement (its first node inside the fill, not in a hole)
            for o, _ in hard:
                c = o[0]
                if _inside(c, rings[0]) and not any(_inside(c, h) for h in rings[1:]):
                    hit = f.rings[0][0]
                    break
        if hit is not None:
            out.append(f"forest {f.asset} has trees on pavement/runway near {hit[0]:.6f},{hit[1]:.6f}")
    return out


def r_exclusions_excess(ctx):
    ex = ctx.dsf.exclusions()
    if len(ex) > 6:
        kinds = sorted({k.split('exclude_')[1] for k, _ in ex})
        return [f"{len(ex)} exclusion zones ({', '.join(kinds)}); moderators: most are not required - "
                "keep only those that remove something actually in the way"]
    return []


def r_runway_shoulder_polys(ctx):
    """Long thin pavement strips hugging a runway edge are usually hand-made shoulders."""
    out = []
    for rw in ctx.apt.runways:
        if rw["kind"] != "land":
            continue
        outer = _runway_rect(ctx.fr, rw, extra_w=15.0)
        for c in ctx.apt.pavements:
            if not c.rings:
                continue
            pts = [ctx.fr.xy(p) for p in c.rings[0]]
            if len(pts) < 4 or not all(_inside(p, outer) for p in pts):
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            span = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
            area = c.area_m2()
            if span > 300 and area / span < 12:
                out.append(f"pavement '{c.name or '(unnamed)'}' (line {c.line_no}) looks like a runway "
                           f"shoulder; use the runway's Shoulder attribute instead")
    return out


def r_short_taxi_segments(ctx):
    """WED measures a route 'segment' between nodes that are ends or junctions: chains of
    degree-2 nodes (curves) count as one segment."""
    short = []
    for ground in (False, True):
        segs = _taxi_segments(ctx, ground)
        adj: dict[str, list[tuple[str, float]]] = {}
        for e, a, b in segs:
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            adj.setdefault(e["a"], []).append((e["b"], L))
            adj.setdefault(e["b"], []).append((e["a"], L))
        stops = {n for n, v in adj.items() if len(v) != 2}
        seen = set()
        for s in stops:
            for nxt, L in adj[s]:
                prev, cur, total = s, nxt, L
                while cur not in stops:
                    a, b = adj[cur]
                    step = a if a[0] != prev else b
                    prev, cur, total = cur, step[0], total + step[1]
                key = tuple(sorted((s, cur))) + (round(total, 1),)
                if key in seen:
                    continue
                seen.add(key)
                if total < 20:
                    short.append(f"{s}-{cur} ({total:.0f} m)")
    return [f"{len(short)} taxi/ground route segment(s) shorter than 20 m between ends/junctions "
            f"(WED error): {', '.join(short[:6])}"] if short else []


def r_double_nodes(ctx):
    nodes = list(ctx.apt.taxi_nodes.items())
    xy = {k: ctx.fr.xy(n["pos"]) for k, n in nodes}
    dup = []
    for i, (a, _) in enumerate(nodes):
        for b, _ in nodes[i + 1:]:
            if math.hypot(xy[a][0] - xy[b][0], xy[a][1] - xy[b][1]) < 1.0:
                dup.append(f"{a}/{b}")
    return [f"{len(dup)} doubled taxi-route node pair(s) (merge them): {', '.join(dup[:8])}"] if dup else []


def r_crossing_edges(ctx):
    segs = _taxi_segments(ctx)
    n = 0
    for i, (e1, a, b) in enumerate(segs):
        for e2, c, d in segs[i + 1:]:
            if {e1["a"], e1["b"]} & {e2["a"], e2["b"]}:
                continue
            if _segs_cross(a, b, c, d):
                n += 1
    return [f"{n} pair(s) of taxi routes cross without a shared node"] if n else []


def r_signs_lights_on_runway(ctx):
    out = []
    for rw in ctx.apt.runways:
        if rw["kind"] != "land":
            continue
        rect = _runway_rect(ctx.fr, rw, extra_w=-0.5)
        name = f"{rw['ends'][0]['name']}/{rw['ends'][1]['name']}"
        signs = [s for s in ctx.apt.signs if _inside(ctx.fr.xy(s["pos"]), rect)]
        lights = [x for x in ctx.apt.lights if _inside(ctx.fr.xy(x["pos"]), rect)]
        if signs:
            out.append(f"{len(signs)} taxi sign(s) on runway {name}, e.g. '{signs[0]['text']}'")
        if lights:
            out.append(f"{len(lights)} light fixture(s) (VASI/PAPI/...) on runway {name}")
        ramps = [s for s in ctx.apt.startups if _inside(ctx.fr.xy(s["pos"]), rect)]
        if ramps:
            out.append(f"ramp start(s) on runway {name}: {[s['name'] for s in ramps]}")
    return out


def r_ramp_ops_type(ctx):
    bad = []
    for s in ctx.apt.startups:
        t = (s.get("meta") or "").split()
        ops = t[1] if len(t) > 1 else "none"
        if s["type"] in ("misc", "hangar") and (ops != "none" or len(t) > 2):
            bad.append(s["name"])
        elif s["classes"] == "helos" and ops != "none":
            bad.append(s["name"] + " (helipad)")
    return [f"operation type/airlines set on non-gate/tie-down ramp start(s): {', '.join(bad[:10])}; "
            "use Ramp Operation Type 'None'"] if bad else []


def r_ground_routes_without_parking(ctx):
    if _taxi_segments(ctx, ground=True) and not ctx.apt.truck_parkings:
        return ["ground (service-road) routes exist without any ground-vehicle parking location"]
    return []


def r_hot_zone_missing(ctx):
    """WED: 'Taxi route is too close to runway X and now must be marked active for X'."""
    out = []
    for rw in ctx.apt.runways:
        if rw["kind"] != "land":
            continue
        ends = {rw["ends"][0]["name"], rw["ends"][1]["name"]}
        rect = _runway_rect(ctx.fr, rw, extra_w=30.0)
        bad = []
        for e, a, b in _taxi_segments(ctx):
            if e["type"] == "runway" or not _seg_hits_poly(a, b, rect):
                continue
            for kind in ("departure", "arrival"):
                marked = {r for z, rws in e["zones"] if z == kind for r in rws.split(",")}
                if not ends <= marked:
                    bad.append(f"{e['a']}-{e['b']}")
                    break
        if bad:
            out.append(f"route(s) {', '.join(bad[:8])} within the runway {'/'.join(sorted(ends))} hot zone "
                       "lack departure+arrival zones for both ends (WED error)")
    return out


def r_hot_zone_far(ctx):
    rws = [(rw, ctx.fr.xy(rw["ends"][0]["pos"]), ctx.fr.xy(rw["ends"][1]["pos"]))
           for rw in ctx.apt.runways if rw["kind"] == "land"]
    if not rws:
        return []
    far = []
    for e, a, b in _taxi_segments(ctx):
        if e["type"] == "runway" or not e["zones"]:
            continue
        d = min(min(_seg_dist(a, p, q), _seg_dist(b, p, q)) for _, p, q in rws)
        if d > 150:
            far.append(f"{e['a']}-{e['b']} ({d:.0f} m)")
    return [f"runway hot-zone (red) route(s) far from any runway: {', '.join(far[:6])}; red routes should "
            "only join the hold-short line to the runway"] if far else []


def r_large_terrain_polys(ctx):
    big = []
    for p in ctx.dsf.polygons:
        if p.asset.startswith("lib/airport/ground/terrain/") and p.rings:
            a = aptdat.ring_area_m2(p.rings[0])
            if a > 100_000:
                big.append(f"{p.asset} ({a / 10_000:.0f} ha)")
    return [f"large terrain polygon(s): {', '.join(big[:4])}; moderators: avoid large "
            "lib/airport/ground/terrain polygons (the boundary makes airport terrain)"] if big else []


def r_ramp_incursion_objects(ctx):
    flat = ("/ground/", "/lights/", "/markings/", "/decals/", "/terrain_FX/")
    objs = [(o, ctx.fr.xy(o.pos)) for o in ctx.dsf.objects if not any(k in o.asset for k in flat)]
    facs = [[ctx.fr.xy(p) for p in f.rings[0]] for f in ctx.dsf.polygons if f.kind == "fac" and f.rings]
    bad = []
    for s in ctx.apt.startups:
        if s["type"] == "legacy":
            continue
        box = _ramp_box(ctx.fr, s, 0.8)
        hit = [o.asset.rsplit("/", 1)[-1] for o, xy in objs if _inside(xy, box)]
        if not hit and any(any(_inside(p, box) for p in f) or any(_inside(c, f) for c in box) for f in facs):
            hit = ["facade"]
        if hit:
            bad.append(f"{s['name']} ({hit[0]})")
    return [f"{len(bad)} ramp start(s) intrude on objects/facades: {', '.join(bad[:8])}"] if bad else []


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


def r_texture_heading(ctx):
    """Directional pavement textures with heading 0 although the polygon is not N-S/E-W aligned."""
    bad = []
    for c in ctx.apt.pavements:
        try:
            code, heading = int(c.header[1]), float(c.header[3])
        except (IndexError, ValueError):
            continue
        directional = 20 <= code <= 38 or 50 <= code <= 57
        if not directional or heading != 0 or not c.rings or c.area_m2() < 500:
            continue
        ang = _principal_angle([ctx.fr.xy(p) for p in c.rings[0]])
        off = min(ang % 90, 90 - ang % 90)
        if off > 15:
            bad.append(f"'{c.name or '(unnamed)'}' (line {c.line_no}, edges at ~{ang:.0f}°)")
    return [f"{len(bad)} pavement(s) with texture heading 0 not matching their layout: "
            f"{', '.join(bad[:5])}"] if bad else []


RULES: list[Rule] = [
    Rule("taxiway-runway-overlap", "warning",
         "Taxiway/runway join issues; taxiways should not overlap runways except near intersections",
         "end taxiway polygons at the runway edge; draw exits with fillets (forum: how to draw taxiway exits)",
         r_taxiway_overlaps_runway),
    Rule("road-exclusions", "error", "Road networks must have corresponding road exclusions",
         "cover every road segment inside the boundary with an Exclusion Zone of type Roads (exclude_net)",
         r_road_exclusions),
    Rule("ramp-airlines", "error", "Ramp start has too many airline assignments (max 3)",
         "assign at most 3 airline codes per ramp start", r_ramp_airlines),
    Rule("assets-outside-boundary", "error",
         "Assets (objects/forests/facades/roads/polygons/exclusions/networks) placed outside airport boundary",
         "keep everything inside the single airport boundary, or extend the boundary if imagery justifies it",
         r_assets_outside_boundary),
    Rule("derive-recommended", "error", "Please derive from the recommended submission",
         "fetch the current recommended version and re-apply the changes", r_derive_recommended),
    Rule("multiple-boundaries", "error", "Airport has multiple boundaries", "keep exactly one 130 boundary",
         r_multiple_boundaries),
    Rule("seed-boundary", "error", "Airport boundary does not trace the airport (new airport placeholder)",
         "replace the seed rectangle with the real perimeter traced on ESRI imagery", r_seed_boundary),
    Rule("ramp-not-serviced", "warning", "Ramp start is not serviced by a nearby taxi route",
         "extend the ATC network so every ramp start has a route close by (WED: Taxi Routes mode)",
         r_ramp_not_serviced),
    Rule("ramp-overlap", "warning", "Overlapping ramp starts / ramp start incursion on other ramp starts",
         "space ramp starts by aircraft size (WED 'ATC+Taxi' mode shows their outlines)", r_ramp_overlap),
    Rule("network-through-ramp", "warning",
         "ATC network joined to / overlapping ramp starts (AI needs room to manoeuvre)",
         "end routes in front of the stands; do not run edges through stand footprints", r_network_through_ramp),
    Rule("terrain10", "error", "lib/g10/terrain10 polygons replaced in XP12",
         "use lib/airport/ground/terrain/... or delete", r_terrain10),
    Rule("objects-on-runway", "error", "Object obstructing runway (bridge/road/building)",
         "remove or move objects off the runway strip", r_objects_on_runway),
    Rule("truck-parking", "warning",
         "Ground-truck parking/destination too far from (or directly on) the ground-route network",
         "place truck parkings near, but not on, a service-road route", r_truck_parking),
    Rule("forest-on-pavement", "error", "Forest incursions (trees on pavement, parking, runway)",
         "cut the forest polygon back or add a forest exclusion over pavement", r_forest_on_pavement),
    Rule("exclusions-excess", "warning", "Most exclusion zones are not required",
         "remove all, test in sim, add back only where something real is in the way", r_exclusions_excess),
    Rule("runway-shoulder-polys", "warning",
         "Taxiway/draped polygons used to fashion runway shoulders",
         "set the runway 'Shoulder' attribute instead", r_runway_shoulder_polys),
    Rule("short-taxi-segments", "error", "Airport contains short (<20 m) taxi-route segments (WED validation)",
         "merge nodes so every route segment is at least 20 m", r_short_taxi_segments),
    Rule("double-nodes", "error", "Taxi routes have doubled nodes", "merge coincident nodes", r_double_nodes),
    Rule("crossing-edges", "warning", "Taxi routes have crossing edges / broken network",
         "split crossing edges at a shared node", r_crossing_edges),
    Rule("signs-lights-on-runway", "error", "Taxi sign / light fixture / ramp start incursion on runway",
         "move signs, VASI/PAPI and ramp starts off the runway surface", r_signs_lights_on_runway),
    Rule("ramp-ops-type", "warning",
         "Ramp operation types and airlines only at gates/tie-downs, 'None' for misc/hangar/helipad",
         "set Ramp Operation Type 'None' and no airlines there", r_ramp_ops_type),
    Rule("ground-routes-no-parking", "warning", "Ground routes exist without ground-vehicle parking locations",
         "add truck parkings or remove the unused ground routes", r_ground_routes_without_parking),
    Rule("hot-zone-missing", "error", "Taxi route too close to runway must be marked active for it (WED)",
         "add 1204 departure/arrival zones for both runway ends on routes near the runway",
         r_hot_zone_missing),
    Rule("hot-zone-far", "warning", "Red taxi-routes should connect hold-short line(s) to runway only",
         "use yellow routes elsewhere on taxiways and ramps", r_hot_zone_far),
    Rule("large-terrain-polys", "warning", "Use of large lib/airport/ground/terrain polygons should be avoided",
         "rely on the airport boundary for airport terrain; keep terrain polygons small", r_large_terrain_polys),
    Rule("ramp-incursion-objects", "warning", "Ramp start incursion on nearby objects or facades",
         "move the ramp start or the object (WED 'Taxi+Flow' mode shows ramp profiles)",
         r_ramp_incursion_objects),
    Rule("texture-heading", "warning", "Taxiway texture heading has not been set",
         "set the texture heading along the pavement, or use a plain texture", r_texture_heading),
]

# Checked by a human (or in the simulator) before review; printed in REVIEW.md.
MANUAL: list[Rule] = [
    Rule("taxiway-exits", "manual", "Taxiway exits drawn with fillets, no gaps or overlaps at runway joins",
         "compare with the forum guide 'how to draw taxiway exits'"),
    Rule("non-movement-pavement", "manual",
         "Taxiway polygons used for non-aircraft areas (roads, car parks, yards, sports fields, windsock circles)",
         "use draped polygons from lib/airport/ground/... or road networks for these areas"),
    Rule("draped-roads", "manual", "Roads made from draped polygons inside the boundary",
         "use the road-network tool or lib/airport/ground/roads (e.g. dark_5m.lin) lines"),
    Rule("autogen-forest-incursion", "manual", "Autogen or forest incursions seen in the simulator",
         "fly over in X-Plane; add exclusions only where autogen/forest intrudes"),
    Rule("boundary-traces-imagery", "manual", "Boundary does not trace the airport contour on imagery",
         "redraw the boundary along the fence/airport edge on ESRI imagery (WED Slippy Map)"),
    Rule("terrain-fx-snapped", "manual", "terrain_FX assets not snapped to terrain polygons",
         "snap lib/airport/ground/terrain_FX lines to the terrain polygon edges for soft edges"),
    Rule("atc-micromanagement", "manual", "Micro-management of the ATC network near ramp starts",
         "keep the network simple; WED connects ramps automatically"),
    Rule("checked-out", "manual", "Airport checked out / locked by another artist",
         "check the Gateway page before working; gwup fetch and upload-prep print the lock"),
    Rule("3d-exists", "manual", "A 3D submission already exists (2D submissions are declined)",
         "always derive from the recommended 3D version"),
    Rule("forest-only-forest", "manual",
         "Forest polygon placed where it is not exclusively forest (buildings/roads/rail/water/fields)",
         "trace forest polygons on ESRI imagery around real tree areas only"),
    Rule("assets-match-imagery", "manual",
         "Location, choice, shape, size, number or orientation of 3D assets does not match ESRI imagery",
         "compare every object and facade with the imagery sheets (gwup overlay)"),
    Rule("no-custom-approach-lights", "manual", "Custom-placed approach lighting objects",
         "use the runway's approach lighting attribute"),
    Rule("realistic-only", "manual", "Runways/objects that do not exist in reality, incomplete or WIP uploads",
         "submit only complete, real-world layouts"),
]


class Ctx:
    def __init__(self, apt, dsf, meta):
        self.apt, self.dsf, self.meta = apt, dsf, meta
        pts = apt.all_points()
        lat0 = sum(p[0] for p in pts) / len(pts) if pts else 0.0
        lon0 = sum(p[1] for p in pts) / len(pts) if pts else 0.0
        self.fr = Frame(lat0, lon0)
        self.bnd = _boundary_xy(self)


def run(apt, dsf, meta=None) -> tuple[list[str], list[str]]:
    ctx = Ctx(apt, dsf, meta)
    errors, warnings = [], []
    for r in RULES:
        try:
            found = r.fn(ctx)
        except Exception as e:  # noqa: BLE001 - a broken heuristic must not hide the others
            warnings.append(f"[{r.id}] rule failed: {e}")
            continue
        for f in found:
            (errors if r.severity == "error" else warnings).append(f"[{r.id}] {f}")
    return errors, warnings


def describe() -> str:
    lines = []
    for r in RULES + MANUAL:
        lines.append(f"{r.severity:8} {r.id:26} {r.title}\n{'':36}fix: {r.fix}")
    return "\n".join(lines)
