"""Check implementations: the code behind the rules in the rules/ folder.

A rule file names one of these checks (`check: <name>`) and may set its parameters;
every parameter has a default here. `gwup rules --checks` lists them all.

To add a new kind of check: write a function `(ctx, opt) -> list[str]` that returns one
message per finding, decorate it with @check("name", param="what it means (default ...)"),
and read parameters with opt.get("param", default).
"""
from __future__ import annotations

import fnmatch
import math
import re
from functools import lru_cache

from .. import aptdat
from .geometry import (SIZE, _inside, _outside, _polys_overlap, _principal_angle, _ramp_box,
                       _runway_rect, _seg_dist, _seg_hits_poly, _segs_cross, _taxi_segments)

CHECKS: dict = {}


def check(name: str, doc: str = "", **params: str):
    """Register a check. params: name -> description incl. default, shown by `gwup rules --checks`."""
    def deco(fn):
        first = (fn.__doc__ or "").strip().split("\n")[0]
        CHECKS[name] = {"fn": fn, "doc": doc or first, "params": params}
        return fn
    return deco


@check("seed_boundary", "New airport still has the placeholder (seed) boundary")
def seed_boundary(ctx, opt):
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


@check("derive_recommended", "Work not based on the recommended Gateway version")
def derive_recommended(ctx, opt):
    meta = ctx.meta or {}
    rec = (meta.get("airport") or {}).get("recommendedSceneryId") or meta.get("recommended_scenery_id")
    par = meta.get("parent_scenery_id")
    if rec and par and int(rec) != int(par):
        return [f"work is based on #{par}, but the recommended submission is #{rec}"]
    return []


@check("ramp_airlines", "Ramp starts with more airline codes than allowed",
       max="largest number of airlines per ramp start (default 3)")
def ramp_airlines(ctx, opt):
    mx = int(opt.get("max", 3))
    out = []
    for s in ctx.apt.startups:
        t = (s.get("meta") or "").split()
        airlines = t[2:] if len(t) > 2 else []
        if len(airlines) > mx:
            out.append(f"ramp start '{s['name']}' has {len(airlines)} airlines (max {mx})")
    return out


# --- generic checks: usable for new rules without writing code -----------------------

def _patterns(opt) -> list[str]:
    v = opt.get("assets", [])
    return [v] if isinstance(v, str) else list(v)


def _matches(asset: str, pats) -> bool:
    return any(fnmatch.fnmatch(asset, pt) for pt in pats)   # '*' also spans folders


@check("asset_forbidden", "Library assets that must not be used",
       assets="asset paths or patterns with * (e.g. lib/g10/terrain10/*)",
       instead="what to use instead, shown in the message (optional)")
def asset_forbidden(ctx, opt):
    pats = _patterns(opt)
    bad = sorted(a for a in ctx.dsf.assets() if _matches(a, pats))
    tail = f" - use {opt['instead']} instead" if opt.get("instead") else ""
    return [f"{a}{tail}" for a in bad]


@check("asset_count_max", "Too many placements of some assets (objects, polygons, forests, lines...)",
       assets="asset paths or patterns with * (default: every asset)",
       max="largest allowed number of placements (default 0)")
def asset_count_max(ctx, opt):
    pats = _patterns(opt) or ["*"]
    mx = int(opt.get("max", 0))
    hits = [o.asset for o in ctx.dsf.objects if _matches(o.asset, pats)]
    hits += [g.asset for g in ctx.dsf.polygons if _matches(g.asset, pats)]
    if len(hits) > mx:
        return [f"{len(hits)} placement(s) of {', '.join(pats)} (max {mx}), e.g. {hits[0]}"]
    return []


@check("polygon_area_max", "Polygons (terrain, forests, facades...) larger than allowed",
       assets="asset paths or patterns with * (default: every polygon)",
       max_ha="largest allowed area in hectares (default 10)")
def polygon_area_max(ctx, opt):
    pats = _patterns(opt) or ["*"]
    mx = float(opt.get("max_ha", 10)) * 10_000
    big = []
    for g in ctx.dsf.polygons:
        if _matches(g.asset, pats) and g.rings:
            a = aptdat.ring_area_m2(g.rings[0])
            if a > mx:
                big.append(f"{g.asset} ({a / 10_000:.0f} ha)")
    return [f"{len(big)} polygon(s) larger than {mx / 10_000:g} ha: {', '.join(big[:4])}"] if big else []



@check("assets_outside_boundary", "Objects, polygons, roads, exclusions, routes or helipads outside the boundary",
       tolerance_m="how far outside still counts as on the boundary (default 10)")
def assets_outside_boundary(ctx, opt):
    if not ctx.bnd:
        return []
    tol = float(opt.get("tolerance_m", 10))
    out = []
    objs = [o for o in ctx.dsf.objects if _outside(ctx, o.pos, tol)]
    if objs:
        out.append(f"{len(objs)} object(s) outside the boundary, e.g. {objs[0].asset} at "
                   f"{objs[0].lat:.6f},{objs[0].lon:.6f}")
    polys = [g for g in ctx.dsf.polygons
             if any(_outside(ctx, pt, tol) for r in g.rings for pt in r)]
    if polys:
        out.append(f"{len(polys)} polygon(s)/facade(s)/forest(s)/line(s) reach outside the boundary, e.g. "
                   f"{polys[0].asset}")
    if any(_outside(ctx, q, tol) for q in ctx.dsf.network_points):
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


@check("road_exclusions", "Road network inside the boundary without road (net) exclusions")
def road_exclusions(ctx, opt):
    pts = ctx.dsf.network_points
    if not pts:
        return []
    boxes = [b for _, b in ctx.dsf.exclusion_boxes("net")]
    bad = [p for p in pts if (not ctx.bnd or not _outside(ctx, p, 0))
           and not any(w <= p[1] <= e and s <= p[0] <= n for w, s, e, n in boxes)]
    return [f"{len(bad)} road-network point(s) inside the boundary are not covered by a road "
            f"exclusion (sim/exclude_net)"] if bad else []


@check("taxiway_overlaps_runway", "Taxiway pavement reaching deep into a runway")
def taxiway_overlaps_runway(ctx, opt):
    out = []
    rects = [(rw, _runway_rect(ctx.fr, rw, shrink_w=5.0)) for rw in ctx.apt.runways if rw["kind"] == "land"]
    for c in ctx.apt.pavements:
        for rw, rect in rects:
            deep = [p for ring in c.rings for p in ring if _inside(ctx.fr.xy(p), rect)]
            if len(deep) >= 3:
                out.append(f"pavement '{c.name or '(unnamed)'}' (line {c.line_no}) has {len(deep)} node(s) "
                           f"more than 5 m inside runway {rw['ends'][0]['name']}/{rw['ends'][1]['name']}")
    return out


@check("pavement_gap", "Taxiway/apron polygons that stop short of a runway or another pavement",
       max_gap_m="largest gap still treated as a join that was meant to close (default 3)",
       min_overlap_m2="overlap a join needs to count as closed (default 1)",
       min_gap_m="smaller gaps are edges snapped together, as WED snaps them (default 0.05)")
def pavement_gap(ctx, opt):
    """A pavement that nearly meets a runway or another pavement must overlap it: an edge laid
    along the other edge leaves a hairline gap of terrain in WED and the sim (XUK0069 apron)."""
    from shapely.geometry import Polygon

    max_gap = float(opt.get("max_gap_m", 3))
    min_ov = float(opt.get("min_overlap_m2", 1))
    min_gap = float(opt.get("min_gap_m", 0.05))
    shapes = []
    for rw in ctx.apt.runways:
        if rw["kind"] == "land":
            shapes.append((f"runway {rw['ends'][0]['name']}/{rw['ends'][1]['name']}",
                           Polygon(_runway_rect(ctx.fr, rw))))
    pav = []
    for c in ctx.apt.pavements:
        rings = [[ctx.fr.xy(p) for p in r] for r in c.rings if len(r) >= 3]
        if rings:
            poly = Polygon(rings[0], rings[1:]).buffer(0)
            pav.append((f"pavement '{c.name or '(unnamed)'}' (line {c.line_no})", poly))
    out = []
    for i, (name, poly) in enumerate(pav):
        for oname, other in shapes + pav[i + 1:]:  # each pavement pair once
            gap = poly.distance(other)
            if gap > max_gap or gap < min_gap:
                continue
            ov = poly.intersection(other).area
            if ov >= min_ov:
                continue
            out.append(f"{name} and {oname}: {gap:.2f} m gap - extend it about 1-2 m into the other")
    return out


@check("draped_join", "Draped road/path ends that stop short of, or only touch, the next surface",
       reach_m="how far beyond an end the next surface is looked for (default 6)",
       depth_m="mean overlap depth a join needs, over the width of the end (default 0.3)",
       max_width_m="widest end still treated as a road or path (default 8)")
def draped_join(ctx, opt):
    """A draped road or path must overlap the next surface where it ends
    (XUK001Z: the user moved three ends in WED by hand)."""
    from shapely.geometry import LineString, Point, Polygon

    reach = float(opt.get("reach_m", 6))
    depth = float(opt.get("depth_m", 0.3))
    max_w = float(opt.get("max_width_m", 8))
    srf = []
    for p in ctx.dsf.polygons:
        if (p.kind == "pol" and p.rings and len(p.rings[0]) >= 4
                and ("/ground/pavement/" in p.asset or "/ground/terrain/" in p.asset)
                and "/grass" not in p.asset):
            ring = [ctx.fr.xy(q) for q in p.rings[0]]
            srf.append((p.asset.rsplit("/ground/", 1)[-1], ring, Polygon(ring).buffer(0), p.rings[0]))
    solid = [("pavement '%s'" % (c.name or "(unnamed)"),
              Polygon([ctx.fr.xy(q) for q in c.rings[0]]).buffer(0))
             for c in ctx.apt.pavements if c.rings and len(c.rings[0]) >= 3]

    def square(a, b, c):
        """True when the corner at b is roughly square"""
        u, v = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
        n = math.hypot(*u) * math.hypot(*v)
        return n > 0 and abs(u[0] * v[0] + u[1] * v[1]) / n < 0.6

    out = []
    for i, (name, ring, poly, ll) in enumerate(srf):
        n = len(ring)
        others = [(o[0], o[2]) for j, o in enumerate(srf) if j != i] + solid
        for k in range(n):
            a, b = ring[k], ring[(k + 1) % n]
            w = math.dist(a, b)
            if not 0.8 <= w <= max_w or poly.area < 3 * w * w:
                continue  # not the narrow end of a strip
            if not (square(ring[k - 1], a, b) and square(a, b, ring[(k + 2) % n])):
                continue
            nx, ny = (b[1] - a[1]) / w, (a[0] - b[0]) / w
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if poly.contains(Point(mid[0] + nx * 0.2, mid[1] + ny * 0.2)):
                nx, ny = -nx, -ny
            # ahead only: what lies beside the strip is a neighbour, not a continuation
            ahead = LineString([(mid[0] - nx * 0.1, mid[1] - ny * 0.1),
                                (mid[0] + nx * reach, mid[1] + ny * reach)])
            hit = [(ahead.intersection(g).distance(Point(mid)), o, g) for o, g in others
                   if ahead.intersects(g)]
            if not hit:
                continue
            gap, oname, g = min(hit, key=lambda h: h[0])
            if gap <= 0.15 and poly.intersection(g).area >= depth * w:
                continue
            lat = (ll[k][0] + ll[(k + 1) % n][0]) / 2
            lon = (ll[k][1] + ll[(k + 1) % n][1]) / 2
            what = f"stops {gap:.1f} m short of" if gap > 0.15 else "only touches"
            out.append(f"{name} end at {lat:.6f},{lon:.6f} {what} {oname} - run it 1-2 m into it")
    return out


@check("objects_on_runway", "3D objects standing on a runway")
def objects_on_runway(ctx, opt):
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



@check("ramp_not_serviced", "Ramp starts with no taxi route nearby",
       min_m="distance always accepted; larger aircraft get 1.5x their size (default 40)")
def ramp_not_serviced(ctx, opt):
    segs = [s for s in _taxi_segments(ctx) if s[0]["type"] != "runway"]
    if not ctx.apt.startups:
        return []
    if not segs:
        # no network at all used to pass silently (XUK006A went to review without taxi routes)
        return [f"{len(ctx.apt.startups)} ramp start(s) but no ATC taxi-route network: add runway, "
                "connector (hot from hold-short to the runway) and apron routes"]
    far = []
    for s in ctx.apt.startups:
        size = (s.get("meta") or "C").split()[:1] or ["C"]
        ws, ln = SIZE.get(size[0], SIZE["C"])
        p = ctx.fr.xy(s["pos"])
        d = min(_seg_dist(p, a, b) for _, a, b in segs)
        if d > max(float(opt.get("min_m", 40)), 1.5 * max(ws, ln)):
            far.append(f"{s['name']} ({d:.0f} m)")
    return [f"{len(far)} ramp start(s) far from any taxi route: {', '.join(far[:8])}"] if far else []


@check("ramp_overlap", "Ramp-start footprints overlapping each other")
def ramp_overlap(ctx, opt):
    boxes = [(s, _ramp_box(ctx.fr, s, 0.85)) for s in ctx.apt.startups if s["type"] != "legacy"]
    pairs = []
    for i, (a, pa) in enumerate(boxes):
        for b, pb in boxes[i + 1:]:
            if aptdat.dist_m(a["pos"], b["pos"]) < 150 and _polys_overlap(pa, pb):
                pairs.append(f"{a['name']}/{b['name']}")
    return [f"{len(pairs)} overlapping ramp start pair(s): {', '.join(pairs[:8])}"] if pairs else []


@check("network_through_ramp", "Taxi routes running through ramp-start footprints")
def network_through_ramp(ctx, opt):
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


@check("truck_parking", "Truck parkings/destinations too far from (or on) the service-road network",
       max_m="largest distance to the network (default 30)")
def truck_parking(ctx, opt):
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
        if d > float(opt.get("max_m", 30)):
            out.append(f"truck {kind} '{p['name']}' is {d:.0f} m from the ground-route network")
        elif d < 1.0:
            out.append(f"truck {kind} '{p['name']}' sits directly on the ground-route network")
    return out


@check("forest_on_pavement", "Forest trees standing on pavement or runways")
def forest_on_pavement(ctx, opt):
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


@check("exclusions_excess", "More exclusion zones than usually needed",
       max="number of exclusion zones still accepted (default 6)")
def exclusions_excess(ctx, opt):
    ex = ctx.dsf.exclusions()
    if len(ex) > int(opt.get("max", 6)):
        kinds = sorted({k.split('exclude_')[1] for k, _ in ex})
        return [f"{len(ex)} exclusion zones ({', '.join(kinds)}); moderators: most are not required - "
                "keep only those that remove something actually in the way"]
    return []


@check("exclusions_unneeded", "Exclusion zones that remove nothing from X-Plane's default scenery",
       min_m2="a zone removing less default forest/autogen/road than this is unneeded (default 20)")
def exclusions_unneeded(ctx, opt):
    """Reads the default tile (as the moderator sees it, no add-ons) and reports every
    exclusion zone under which it has nothing of the zone's type."""
    from . import default_scenery as ds
    use = ds.exclusion_use(ctx.dsf, float(opt.get("min_m2", 20)))
    bad = [u for u in use if u["useless"]]
    if not bad:
        return []
    kinds = sorted({u["kind"] for u in bad})
    where = "; ".join(f"{u['kind']} {u['box'][1]:.5f},{u['box'][0]:.5f}..{u['box'][3]:.5f},{u['box'][2]:.5f}"
                      for u in bad[:4])
    more = f" (+{len(bad) - 4} more)" if len(bad) > 4 else ""
    return [f"{len(bad)} of {len(use)} exclusion zones ({', '.join(kinds)}) remove nothing from the "
            f"default scenery: {where}{more} - delete them (moderator: 'Exclusions are not required')"]


@check("runway_shoulder_polys", "Pavement strips used as hand-made runway shoulders")
def runway_shoulder_polys(ctx, opt):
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


@check("short_taxi_segments", "Taxi/ground route segments shorter than WED accepts",
       min_m="shortest segment between ends/junctions (default 20)")
def short_taxi_segments(ctx, opt):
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
                if total < float(opt.get("min_m", 20)):
                    short.append(f"{s}-{cur} ({total:.0f} m)")
    return [f"{len(short)} taxi/ground route segment(s) shorter than {opt.get('min_m', 20)} m between ends/junctions "
            f"(WED error): {', '.join(short[:6])}"] if short else []


@check("double_nodes", "Taxi route nodes on top of each other")
def double_nodes(ctx, opt):
    nodes = list(ctx.apt.taxi_nodes.items())
    xy = {k: ctx.fr.xy(n["pos"]) for k, n in nodes}
    dup = []
    for i, (a, _) in enumerate(nodes):
        for b, _ in nodes[i + 1:]:
            if math.hypot(xy[a][0] - xy[b][0], xy[a][1] - xy[b][1]) < 1.0:
                dup.append(f"{a}/{b}")
    return [f"{len(dup)} doubled taxi-route node pair(s) (merge them): {', '.join(dup[:8])}"] if dup else []


@check("crossing_edges", "Taxi routes crossing without a shared node")
def crossing_edges(ctx, opt):
    # taxi routes and ground (service-road) routes both count: WED refuses a crossing of any two
    # ATC routing lines without a node ("crossing ATC routing lines ... Split the lines")
    segs = _taxi_segments(ctx) + _taxi_segments(ctx, ground=True)
    n = 0
    for i, (e1, a, b) in enumerate(segs):
        for e2, c, d in segs[i + 1:]:
            if {e1["a"], e1["b"]} & {e2["a"], e2["b"]}:
                continue
            if _segs_cross(a, b, c, d):
                n += 1
    return [f"{n} pair(s) of taxi/service-road routes cross without a shared node (WED error): split both "
            "at the crossing and join them in one node"] if n else []


@check("signs_lights_on_runway", "Taxi signs, light fixtures or ramp starts on a runway")
def signs_lights_on_runway(ctx, opt):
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


@check("ramp_record", "Ramp start records WED cannot read (1301 without size and operation type)")
def ramp_record(ctx, opt):
    """WED's apt.dat import stops at a 1301 line without both fields ('bad ramp start record')
    and imports nothing; a helicopter or misc start still needs 'none' as its operation type."""
    bad = [s["name"] for s in ctx.apt.startups if s.get("meta") is not None and len(s["meta"].split()) < 2]
    return [f"1301 line(s) without size and operation type: {', '.join(bad[:10])} - write e.g. "
            "'1301 A none' (WED import fails on them)"] if bad else []


@check("ramp_ops_type", "Operation type or airlines on misc/hangar/helipad ramp starts")
def ramp_ops_type(ctx, opt):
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


@check("hot_zone_missing", "Routes near a runway without departure/arrival hot zones (WED)")
def hot_zone_missing(ctx, opt):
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


def _runway_name(rw) -> str:
    return f"{rw['ends'][0]['name']}/{rw['ends'][1]['name']}"


def _edge_on_runway(fr, e, a, b, rw) -> bool:
    """A runway route belongs to rw when it carries rw's name or lies along rw."""
    names = {_runway_name(rw), f"{rw['ends'][1]['name']}/{rw['ends'][0]['name']}"}
    if e["name"].strip() in names:
        return True
    own = _runway_rect(fr, rw, extra_w=5.0)
    return _inside(a, own) and _inside(b, own)


@check("hot_zone_crossing_runway", "Runway routes crossing another runway without its hot zones (WED)")
def hot_zone_crossing_runway(ctx, opt):
    """WED: 'Taxi route 17/35 is too close to runway 11 and now must be marked active for 11'.
    hot_zone_missing skips runway routes; at crossing runways the runway route of one runway
    needs departure+arrival zones for the other near the crossing."""
    out = []
    lands = [rw for rw in ctx.apt.runways if rw["kind"] == "land"]
    for rw in lands:
        ends = {rw["ends"][0]["name"], rw["ends"][1]["name"]}
        rect = _runway_rect(ctx.fr, rw, extra_w=30.0)
        bad = []
        for e, a, b in _taxi_segments(ctx):
            if e["type"] != "runway" or _edge_on_runway(ctx.fr, e, a, b, rw):
                continue
            if not _seg_hits_poly(a, b, rect):
                continue
            for kind in ("departure", "arrival"):
                marked = {r for z, rws in e["zones"] if z == kind for r in rws.split(",")}
                if not ends <= marked:
                    bad.append(f"{e['a']}-{e['b']}" + (f" ({e['name']})" if e["name"] else ""))
                    break
        if bad:
            out.append(f"runway route(s) {', '.join(bad[:8])} cross runway {_runway_name(rw)} without departure+"
                       f"arrival zones for {','.join(sorted(ends))} (WED error): split the runway route a "
                       "short way either side of the crossing and mark only those segments")
    return out


@check("hot_zone_dead_end", "Hot-zone taxi routes not connected to other routes at both ends (WED)")
def hot_zone_dead_end(ctx, opt):
    """WED: 'Taxi routes with HotZone tags must be connected on both ends to other taxi routes'.
    A hold-short edge that stops at its hold-short node (nothing beyond it) is the usual case.
    Runway-type routes are not judged: WED's own export tags them with their runway's zones, and
    they end at the runway ends by design (XEP000A #113565 validated and uploaded so)."""
    edges = [e for e in ctx.apt.taxi_edges if e["type"] != "ground"]
    degree: dict[str, int] = {}
    for e in edges:
        for n in (e["a"], e["b"]):
            degree[n] = degree.get(n, 0) + 1
    bad = []
    for e in edges:
        if not e["zones"] or e["type"] == "runway":
            continue
        ends = [n for n in (e["a"], e["b"]) if degree.get(n, 0) < 2]
        if ends:
            bad.append(f"{e['a']}-{e['b']} (loose end at node {', '.join(ends)})")
    return [f"hot-zone route(s) {', '.join(bad[:8])}: continue the route past the hold-short node "
            "to the apron/parking routes (WED error)"] if bad else []


@check("object_string_format", "Object strings (.str) WED cannot read from the DSF")
def object_string_format(ctx, opt):
    """WED imports a .str only from 4-coordinate points (bezier form, as WED itself writes it) with
    a whole-metre spacing; with 2-coordinate points it keeps the string but drops every point
    ('Linear feature Object String needs at least two points')."""
    bad = []
    for p in ctx.dsf.polygons:
        if p.kind != "str":
            continue
        why = []
        if p.depth != 4 or any(c != 4 for c in p.point_coords):
            why.append(f"{p.depth} coordinates per point")
        try:
            if float(p.param) != int(float(p.param)):
                why.append(f"spacing {p.param}")
        except ValueError:
            why.append(f"spacing {p.param!r}")
        if why:
            bad.append(f"{p.asset.rsplit('/', 1)[-1]} ({', '.join(why)})")
    return [f"object string(s) {', '.join(bad[:6])}: write 'BEGIN_POLYGON <idx> <whole metres> 4' and "
            "'POLYGON_POINT lon lat ctrl_lon ctrl_lat' (ctrl = the point for a straight string)"] if bad else []


@check("hot_zone_far", "Runway hot-zone (red) routes far from any runway",
       max_m="largest distance from a runway (default 150)")
def hot_zone_far(ctx, opt):
    rws = [(rw, ctx.fr.xy(rw["ends"][0]["pos"]), ctx.fr.xy(rw["ends"][1]["pos"]))
           for rw in ctx.apt.runways if rw["kind"] == "land"]
    if not rws:
        return []
    far = []
    for e, a, b in _taxi_segments(ctx):
        if e["type"] == "runway" or not e["zones"]:
            continue
        d = min(min(_seg_dist(a, p, q), _seg_dist(b, p, q)) for _, p, q in rws)
        if d > float(opt.get("max_m", 150)):
            far.append(f"{e['a']}-{e['b']} ({d:.0f} m)")
    return [f"runway hot-zone (red) route(s) far from any runway: {', '.join(far[:6])}; red routes should "
            "only join the hold-short line to the runway"] if far else []


@check("ramp_incursion_objects", "Ramp starts overlapping objects or facades")
def ramp_incursion_objects(ctx, opt):
    flat = ("/ground/", "/lights/", "/markings/", "/decals/", "/terrain_FX/")
    objs = [(o, ctx.fr.xy(o.pos)) for o in ctx.dsf.objects if not any(k in o.asset for k in flat)]
    facs, lines = [], []          # closed buildings vs open line facades (fences, walls, jetways)
    for f in ctx.dsf.polygons:
        if f.kind == "fac" and f.rings:
            ring = [ctx.fr.xy(p) for p in f.rings[0]]
            if re.search(r"fenc|wall|jetway", f.asset, re.I):
                lines.append((ring, "jetway" in f.asset.lower()))
            else:
                facs.append(ring)
    bad = []
    for s in ctx.apt.startups:
        if s["type"] == "legacy":
            continue
        box = _ramp_box(ctx.fr, s, 0.8)
        hit = [o.asset.rsplit("/", 1)[-1] for o, xy in objs if _inside(xy, box)]
        if not hit and any(any(_inside(p, box) for p in f) or any(_inside(c, f) for c in box) for f in facs):
            hit = ["facade"]
        # an open fence is a line, not an area: only its segments can cut the stand. A jetway
        # at a gate start is meant to reach the aircraft
        if not hit and any(any(_seg_hits_poly(a, b, box) for a, b in zip(r, r[1:]))
                           for r, jw in lines if not (jw and s["type"] == "gate")):
            hit = ["fence/wall"]
        if hit:
            bad.append(f"{s['name']} ({hit[0]})")
    return [f"{len(bad)} ramp start(s) intrude on objects/facades: {', '.join(bad[:8])}"] if bad else []



_MOVABLE = "*/aircraft/*,*/Vehicles/*,*/vehicles/*,*/Ramp_Equipment/*,*/deicing/*,*/fire_department/*,*/Fueling_Stations/*"


@check("objects_overlap", "Parked aircraft, vehicles and ramp equipment whose real models overlap",
       assets=f"comma-separated globs of the assets compared (default {_MOVABLE})",
       min_m2="smallest overlap reported, m2 (default 3: footprints are rasterised on a 0.5 m grid, so bare touching can count 1-2 m2)")
def objects_overlap(ctx, opt):
    """Uses the model's real plan view (Laminar .obj mesh), not the placement point: a static
    aircraft's origin is its nose gear, so most of the body lies behind the point."""
    from .. import objshape
    pats = opt.get("assets") or _MOVABLE
    pats = [p.strip() for p in pats.split(",")] if isinstance(pats, str) else list(pats)
    res, min_m2 = 0.5, float(opt.get("min_m2", 3))
    items = []
    for i, o in enumerate(ctx.dsf.objects):
        if not _matches(o.asset, pats):
            continue
        ext = objshape.extent(o.asset)
        if not ext:
            continue
        x, y = ctx.fr.xy(o.pos)
        r = max(math.hypot(a, b) for a in ext[:2] for b in ext[2:])
        items.append((i, o, x, y, r))
    cache, bad = {}, []
    for k, (i, o, x, y, r) in enumerate(items):
        for j, p, x2, y2, r2 in items[k + 1:]:
            if math.hypot(x - x2, y - y2) >= r + r2:
                continue
            for n, q, qx, qy in ((i, o, x, y), (j, p, x2, y2)):
                if n not in cache:
                    cache[n] = objshape.cells(q.asset, qx, qy, q.heading, res) or set()
            m2 = len(cache[i] & cache[j]) * res * res
            if m2 >= min_m2:
                bad.append(f"o{i}/o{j} {m2:.0f} m2")
    return [f"{len(bad)} pair(s) of objects overlap (real model footprints): {', '.join(bad[:12])}"
            + (" ..." if len(bad) > 12 else "")] if bad else []


def _grid_fit(edges, heading, tol):
    """Metres of edges within tol of the slab grid (heading, +90, +180, +270)."""
    return sum(L for a, L in edges if abs((a - heading + 45) % 90 - 45) <= tol)


@check("texture_heading", "Texture heading of concrete/patterned pavement does not follow its edges",
       min_deg="smallest misalignment reported (default 15)",
       split_m="edge metres in another direction that call for a split (default 200)")
def texture_heading(ctx, opt):
    """Concrete slabs and patterned asphalt (apt.dat pavements and draped lib/airport/ground/pavement
    polygons, plain.pol excepted) whose texture heading does not match the pavement's straight edges, whatever the value.
    The texture is a square grid, so headings 90 deg apart count as the same."""
    tol, split_m = float(opt.get("min_deg", 15)), float(opt.get("split_m", 200))
    items = []
    for c in ctx.apt.pavements:
        try:
            code, heading = int(c.header[1]), float(c.header[3])
        except (IndexError, ValueError):
            continue
        if (code == 2 or 20 <= code <= 38 or 50 <= code <= 57) and c.rings and c.area_m2() >= 500:
            items.append((f"'{c.name or '(unnamed)'}' (line {c.line_no})", heading, c.rings))
    for n, p in enumerate(ctx.dsf.polygons):
        # 65535 = UV-mapped, no heading
        if p.kind == "pol" and p.asset.startswith("lib/airport/ground/pavement/") \
                and not p.asset.endswith("/plain.pol") and p.rings \
                and p.param.lstrip("-").isdigit() and int(p.param) < 65535 and aptdat.ring_area_m2(p.rings[0]) >= 100:
            items.append((f"draped {'/'.join(p.asset.split('/')[-2:])} (polygon {n})", float(p.param), p.rings))
    outer = [[ctx.fr.xy(q) for q in c.rings[0]] for c in ctx.apt.pavements if c.rings]
    bad, split = [], []
    for name, heading, rings in items:
        own = [ctx.fr.xy(q) for q in rings[0]]
        others = [o for o in outer if o != own]
        edges = []
        for r in rings:
            xy = [ctx.fr.xy(q) for q in r]
            for (x1, y1), (x2, y2) in zip(xy, xy[1:] + xy[:1]):
                L = math.hypot(x2 - x1, y2 - y1)
                mid = ((x1 + x2) / 2, (y1 + y2) / 2)
                # shorter ones are fillets; an edge inside another pavement is a seam, not a slab edge
                if L >= 10 and not any(_inside(mid, o) for o in others):
                    edges.append((math.degrees(math.atan2(x2 - x1, y2 - y1)) % 360, L))
        if not edges:
            continue
        best = max((a % 90 for a, _ in edges), key=lambda h: _grid_fit(edges, h, tol))
        if _grid_fit(edges, heading, tol) < .6 * _grid_fit(edges, best, tol):
            bad.append(f"{name}: {heading:.0f}°, edges at {best:.0f}°/{best + 90:.0f}°")
            continue
        rest = [(a, L) for a, L in edges if abs((a - heading + 45) % 90 - 45) > tol]
        if rest:
            other = max((a % 90 for a, _ in rest), key=lambda h: _grid_fit(rest, h, tol / 2))
            m = _grid_fit(rest, other, tol / 2)
            if m >= split_m:
                split.append(f"{name}: {heading:.0f}°, but {m:.0f} m of edges at {other:.0f}°/{other + 90:.0f}°")
    out = []
    if bad:
        out.append(f"{len(bad)} pavement(s) with a texture heading that does not follow their edges: "
                   f"{'; '.join(bad[:6])}")
    if split:
        out.append(f"{len(split)} pavement(s) run in two directions, one texture heading cannot fit both - "
                   f"split them where the direction changes: {'; '.join(split[:6])}")
    return out


# --- checks added from the moderator's recurring phrases (2026-12 comment survey) ------

_FEATURES = {
    "ramp_starts": lambda c: [s for s in c.apt.startups],
    "runways": lambda c: c.apt.runways,
    "helipads": lambda c: c.apt.helipads,
    "boundaries": lambda c: c.apt.boundaries,
    "windsocks": lambda c: c.apt.windsocks,
    "beacons": lambda c: c.apt.beacons,
    "viewpoints": lambda c: c.apt.viewpoints,
    "signs": lambda c: c.apt.signs,
    "frequencies": lambda c: c.apt.freqs,
    "taxi_routes": lambda c: [e for e in c.apt.taxi_edges if e["type"] != "ground"],
    "ground_routes": lambda c: [e for e in c.apt.taxi_edges if e["type"] == "ground"],
    "truck_parkings": lambda c: c.apt.truck_parkings,
    "exclusions": lambda c: c.dsf.exclusions(),
    "objects": lambda c: c.dsf.objects,
}


@check("feature_count", "Too few or too many of one kind of airport feature",
       what="one of: " + ", ".join(_FEATURES),
       min="smallest allowed number (optional)", max="largest allowed number (optional)",
       only_if="count only when the airport has this other feature (optional, same names as 'what')")
def feature_count(ctx, opt):
    what = str(opt.get("what", ""))
    if what not in _FEATURES:
        raise ValueError(f"feature_count: unknown 'what: {what}'")
    cond = opt.get("only_if")
    if cond and not _FEATURES[str(cond)](ctx):
        return []
    n = len(_FEATURES[what](ctx))
    name = what.replace("_", " ")
    if "min" in opt and n < int(opt["min"]):
        return [f"airport has {n} {name} (at least {opt['min']} expected)"]
    if "max" in opt and n > int(opt["max"]):
        return [f"airport has {n} {name} (at most {opt['max']} allowed)"]
    return []


@check("airport_parts_outside_boundary",
       "Runways, pavements, ramp starts, windsocks, beacons or signs outside the boundary",
       tolerance_m="how far outside still counts as on the boundary (default 5)")
def airport_parts_outside_boundary(ctx, opt):
    if not ctx.bnd:
        return []
    tol = float(opt.get("tolerance_m", 5))
    out = []
    for rw in ctx.apt.runways:
        if any(_outside(ctx, e["pos"], tol) for e in rw["ends"]):
            out.append(f"runway {rw['ends'][0]['name']}/{rw['ends'][1]['name']} reaches outside the boundary")
    pav = [c for c in ctx.apt.pavements if any(_outside(ctx, q, tol) for r in c.rings for q in r)]
    if pav:
        out.append(f"{len(pav)} pavement(s) reach outside the boundary, e.g. line {pav[0].line_no}")
    for label, items in (("ramp start", ctx.apt.startups), ("windsock", ctx.apt.windsocks),
                         ("beacon", ctx.apt.beacons), ("sign", ctx.apt.signs)):
        bad = [x for x in items if _outside(ctx, x["pos"], tol)]
        if bad:
            out.append(f"{len(bad)} {label}(s) outside the boundary")
    return out


@check("truck_parking_in_facade", "Ground-truck parkings or destinations inside a closed facade")
def truck_parking_in_facade(ctx, opt):
    facs = [[ctx.fr.xy(q) for q in f.rings[0]] for f in ctx.dsf.polygons
            if f.kind == "fac" and f.rings and len(f.rings[0]) >= 3]
    bad = [t["name"] or "(unnamed)" for t in ctx.apt.truck_parkings + ctx.apt.truck_dests
           if any(_inside(ctx.fr.xy(t["pos"]), f) for f in facs)]
    return [f"{len(bad)} truck parking/destination(s) inside a facade: {', '.join(bad[:6])}"] if bad else []


@check("network_connectivity", "ATC taxi-route network split into separate parts",
       max_parts="largest number of separate parts accepted (default 1)")
def network_connectivity(ctx, opt):
    adj: dict = {}
    for e in ctx.apt.taxi_edges:
        if e["type"] == "ground":
            continue
        adj.setdefault(e["a"], set()).add(e["b"])
        adj.setdefault(e["b"], set()).add(e["a"])
    seen, parts = set(), []
    for n in adj:
        if n in seen:
            continue
        stack, comp = [n], set()
        while stack:
            x = stack.pop()
            if x not in comp:
                comp.add(x)
                stack.extend(adj[x] - comp)
        seen |= comp
        parts.append(len(comp))
    mx = int(opt.get("max_parts", 1))
    if len(parts) > mx:
        small = sorted(parts)[:-1]
        return [f"taxi-route network has {len(parts)} separate parts (smaller ones: {small[:6]} node(s))"]
    return []


@check("airport_name", "Airport name edited against Gateway conventions",
       no_icao_prefix="'yes' = the name must not start with the airport's ICAO code (default yes)",
       max_length="longest allowed name (default 40)")
def airport_name(ctx, opt):
    name, icao = ctx.apt.name.strip(), ctx.apt.icao.strip()
    out = []
    if str(opt.get("no_icao_prefix", "yes")).lower() in ("yes", "true", "1") and icao and \
            name.upper().startswith(icao.upper()):
        out.append(f"airport name '{name}' is prefixed with the ICAO code")
    if len(name) > int(opt.get("max_length", 40)):
        out.append(f"airport name is {len(name)} characters long (max {opt.get('max_length', 40)})")
    return out


@check("library_status", "Assets that are not public Laminar library paths (private, deprecated, unknown)",
       statuses="statuses that count (default: private | deprecated | embargoed | unknown)")
def library_status(ctx, opt):
    from .. import library
    st = opt.get("statuses") or ["private", "deprecated", "embargoed", "unknown"]
    st = [s.strip() for s in (st.split("|") if isinstance(st, str) else st)]
    cls = library.classify(ctx.dsf.assets())
    return [f"asset not allowed on Gateway ({k}): {a}" for k in st for a in cls.get(k, [])]


_DEFAULT_WHAT = {
    "forest_on_built": "default forest on pavement, runway, buildings or objects",
    "forest_inside": "default forest inside the airport boundary",
    "autogen_on_built": "default autogen on pavement/buildings outside the boundary",
    "roads_on_built": "default road network on pavement, runway or buildings",
}


@check("default_scenery", "What X-Plane's default scenery (no add-ons) shows on the airport",
       what="forest_on_built | forest_inside | autogen_on_built | roads_on_built (default forest_on_built)",
       min_m2="smallest area reported (default 50)",
       edge_m="slivers this close to the boundary line are ignored (default 6)",
       exclusion="exclusion zone that fixes it, shown in the message (default Forests)")
def default_scenery(ctx, opt):
    """Reads Laminar's global scenery tile (not add-ons) and finds default forests, autogen and
    roads that the airport's boundary, exclusion zones and buildings do not remove."""
    from . import default_scenery as ds
    if not hasattr(ctx, "_default_scenery"):
        ctx._default_scenery = ds.analyse(ctx.apt, ctx.dsf, float(opt.get("edge_m", 6)))
    res = ctx._default_scenery
    if not res:
        return []
    what = opt.get("what", "forest_on_built")
    found = ds.spots(res["canvas"], res[what], float(opt.get("min_m2", 50)))
    if not found:
        return []
    where = ", ".join(f"{a:.0f} m2 at {la:.5f},{lo:.5f}" for a, la, lo in found[:5])
    more = f" (+{len(found) - 5} more)" if len(found) > 5 else ""
    return [f"{_DEFAULT_WHAT.get(what, what)}: {where}{more} - if imagery shows open ground there, add one "
            f"'{opt.get('exclusion', 'Forests')}' exclusion zone covering just that spot (or check the boundary); "
            f"no zones anywhere else"]


@lru_cache(maxsize=1)
def _fac_files() -> dict:
    """Virtual .fac path -> its real file (first library.txt entry)."""
    from .. import config, library
    out = {}
    for lib in sorted(config.DEFAULT_SCENERY.glob("*/library.txt")):
        for raw in lib.read_text(encoding="utf-8", errors="replace").splitlines():
            t = raw.split()
            if t and t[0] in library.EXPORT_KEYS and len(t) >= 3 and t[-1].lower().endswith(".fac"):
                vp = library._virtual_path(t)
                if vp:
                    out.setdefault(vp, lib.parent / t[-1])
    return out


@lru_cache(maxsize=256)
def _fac_ring(asset: str):
    p = _fac_files().get(asset)
    try:
        for line in open(p, encoding="latin-1"):
            t = line.split()
            if t and t[0] == "RING":
                return int(t[1])
    except (OSError, TypeError, ValueError, IndexError):
        pass
    return None


@check("line_facade_outline", "Line (RING 0) facades drawn as a closed building outline")
def line_facade_outline(ctx, opt):
    """Arched/quonset hangars and garage rows are RING 0 facades: the points are a line (an
    arched hangar's ridge, a garage row's front), not the footprint. Drawn round a building they
    become a U of walls with the arch extruded along every side."""
    bad = []
    for i, f in enumerate(ctx.dsf.polygons):
        if f.kind != "fac" or not f.rings or not any(k in f.asset for k in ("/hangars/", "/buildings/")):
            continue                     # fences and walls may run round a whole site
        if _fac_ring(f.asset) != 0:
            continue
        pts = [ctx.fr.xy(p) for p in f.rings[0]]
        single = any(k in f.asset for k in ("/arched/", "/quonset/"))
        turn = 0.0
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            h1, h2 = math.atan2(b[1] - a[1], b[0] - a[0]), math.atan2(c[1] - b[1], c[0] - b[0])
            turn += abs((math.degrees(h2 - h1) + 180) % 360 - 180)
        if (single and len(pts) > 2) or turn >= 170:   # a U or a full ring: an outline, not a row
            bad.append(f"{f.asset.rsplit('/', 2)[-2]}/{f.asset.rsplit('/', 1)[-1]} ({len(pts)} points)")
    return [f"{len(bad)} line facade(s) drawn round a footprint: {', '.join(bad[:8])} - draw an arched/"
            "quonset hangar as its 2-point centreline, or use a closed (RING 1) facade"] if bad else []


@check("apt_winding", "Pavement or boundary rings wound the wrong way (WED: 'is wound clock wise')")
def apt_winding(ctx, opt):
    """WED wants every outer ring of a taxiway, boundary or other apt.dat polygon counter-clockwise
    and every hole clockwise; a script that orients rings in image pixels (y down) gets it backwards."""
    bad = []
    for c in ctx.apt.chains:
        if c.kind not in ("pavement", "boundary") or not c.rings:
            continue
        for k, r in enumerate(c.rings):
            if len(r) < 3:
                continue
            pts = [ctx.fr.xy(p) for p in r]
            a = sum(pts[i - 1][0] * pts[i][1] - pts[i][0] * pts[i - 1][1] for i in range(len(pts)))
            if (a < 0) == (k == 0):
                name = " ".join(c.header[4:] if c.kind == "pavement" else c.header[1:]) or c.kind
                bad.append(f"{c.kind} '{name}' {'outer ring' if k == 0 else 'hole'} wound "
                           f"{'clockwise' if k == 0 else 'counter-clockwise'}")
    return [f"{len(bad)} ring(s) wound the wrong way: {'; '.join(bad[:8])} - reverse them "
            "(outer rings counter-clockwise, holes clockwise)"] if bad else []


@check("boundary_close_vertices", "Airport boundary vertices too close together "
       "(WED: 'Airport Boundary has too close (<30m) vertices')",
       min_m="vertices closer than this are an error (default 30)")
def boundary_close_vertices(ctx, opt):
    """WED refuses a boundary in which any two vertices (not only neighbours, holes included)
    are less than 30 m apart."""
    min_m = float(opt.get("min_m", 30))
    out = []
    for c in ctx.apt.boundaries:
        pts = [(k, i, p) for k, r in enumerate(c.rings) for i, p in enumerate(r)]
        close = []
        for n, (k1, i1, p1) in enumerate(pts):
            for k2, i2, p2 in pts[n + 1:]:
                d = aptdat.dist_m(p1, p2)
                if d < min_m:
                    close.append((d, f"{'' if k1 == 0 else f'hole {k1} '}#{i1 + 1}/"
                                     f"{'' if k2 == 0 else f'hole {k2} '}#{i2 + 1} {d:.0f} m"))
        if close:
            name = " ".join(c.header[1:]) or "boundary"
            close.sort()
            out.append(f"airport boundary '{name}': {len(close)} vertex pair(s) closer than {min_m:g} m "
                       f"(WED error): {', '.join(t for _, t in close[:6])} - merge the two corners "
                       "or move one along its edge")
    return out


@check("jagged_outlines", "Pavement or draped polygons with spikes or zigzags",
       spike_deg="corner sharper than this is a spike (default 30)",
       zig_m="a turn back within this distance counts as a zigzag step (default 5)")
def jagged_outlines(ctx, opt):
    """Outlines traced from a pixel mask zigzag (left-right-left over a few metres) and grow
    spikes. Moderators want clean shapes: straight edges, few nodes, fillets instead of steps.
    A single pointed fillet tip is fine; flagged are >=2 spikes or >=3 zigzag steps per polygon."""
    spike_deg, zig_m = float(opt.get("spike_deg", 30)), float(opt.get("zig_m", 5))

    def ring_stats(pts):
        n = len(pts)
        if n < 4:
            return 0, 0
        turn, edge = [], []
        for i in range(n):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
            h1, h2 = math.atan2(b[1] - a[1], b[0] - a[0]), math.atan2(c[1] - b[1], c[0] - b[0])
            turn.append((math.degrees(h2 - h1) + 180) % 360 - 180)
            edge.append(math.dist(b, c))
        spikes = sum(abs(t) > 180 - spike_deg for t in turn)
        zig = sum(1 for i in range(n) if edge[i] < zig_m and abs(turn[i]) > 20
                  and abs(turn[(i + 1) % n]) > 20 and turn[i] * turn[(i + 1) % n] < 0)
        return spikes, zig
    out = []
    items = [(f"pavement '{' '.join(c.header[4:])}'", c.rings) for c in ctx.apt.pavements if c.rings]
    items += [(f"{f.asset.rsplit('/', 2)[-2]}/{f.asset.rsplit('/', 1)[-1]}", f.rings)
              for f in ctx.dsf.polygons if f.kind == "pol" and f.rings]
    for name, rings in items:
        s = z = 0
        for r in rings:
            a, b = ring_stats([ctx.fr.xy(p) for p in r])
            s, z = s + a, z + b
        if s >= 2 or z >= 3:
            out.append(f"{name}: {s} spike(s), {z} zigzag step(s)")
    return [f"{len(out)} jagged outline(s): {'; '.join(out[:6])} - redraw with straight edges and "
            "few nodes (no mask-traced zigzags)"] if out else []


# --- connectivity and WED warnings that reached the user (UKLJ, 2026-12-18) ------------

def _surface(ctx):
    """(land runway polygons, [(name, pavement polygon)]) in the local metric frame."""
    from shapely.geometry import Polygon
    rws = [Polygon(_runway_rect(ctx.fr, rw)) for rw in ctx.apt.runways if rw["kind"] == "land"]
    pav = []
    for c in ctx.apt.pavements:
        rings = [[ctx.fr.xy(p) for p in r] for r in c.rings if len(r) >= 3]
        if rings:
            pav.append((c.name or f"line {c.line_no}", Polygon(rings[0], rings[1:]).buffer(0)))
    return rws, pav


@check("route_off_pavement", "Taxi routes leaving the pavement: a taxiway stops short or a corner is cut",
       max_m="length of one route allowed outside pavement and runways (default 3)",
       slack_m="how far outside the traced edge still counts as on it (default 1.5)")
def route_off_pavement(ctx, opt):
    """A connector that ended 9 m before the runway passed pavement_gap (it looks at gaps <= 3 m)."""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    rws, pav = _surface(ctx)
    if not pav:
        return []                        # grass field without drawn taxiways
    area = unary_union(rws + [p for _, p in pav]).buffer(float(opt.get("slack_m", 1.5)))
    bad = []
    for e, a, b in _taxi_segments(ctx):
        if e["type"] == "runway":
            continue
        off = LineString([a, b]).difference(area).length
        if off > float(opt.get("max_m", 3)):
            bad.append((off, f"{e['a']}-{e['b']} '{e.get('name', '')}' ({off:.0f} m)"))
    bad.sort(reverse=True)
    return [f"{len(bad)} taxi route(s) leave the pavement: {', '.join(t for _, t in bad[:8])}"] if bad else []


@check("pavement_islands", "Pavement pieces not connected to the runway system",
       min_m2="smaller pieces are ignored (default 200)")
def pavement_islands(ctx, opt):
    from shapely.ops import unary_union
    rws, pav = _surface(ctx)
    if not rws or not pav:
        return []
    whole = unary_union(rws + [p for _, p in pav])
    parts = list(getattr(whole, "geoms", [whole]))
    out = []
    for q in parts:
        if q.area < float(opt.get("min_m2", 200)) or any(q.intersects(r) for r in rws):
            continue
        names = [n for n, p in pav if p.intersects(q)]
        out.append(f"{', '.join(names[:4])} ({q.area:.0f} m2) does not connect to any runway")
    return out


@check("pavement_unused", "Taxiways or stands with neither a taxi route nor a ramp start",
       min_m2="smaller pieces are ignored (default 200)")
def pavement_unused(ctx, opt):
    from shapely.geometry import LineString, Point
    segs = [LineString([a, b]) for _, a, b in _taxi_segments(ctx)]
    if not segs:
        return []                        # no network at all: ramp_not_serviced reports it
    ramps = [Point(ctx.fr.xy(s["pos"])) for s in ctx.apt.startups]
    bad = [n for n, p in _surface(ctx)[1] if p.area >= float(opt.get("min_m2", 200))
           and not any(p.contains(r) for r in ramps)
           and not any(s.intersection(p).length > 5 for s in segs)]
    return [f"{len(bad)} pavement(s) with no taxi route and no ramp start: {', '.join(bad[:10])}"] if bad else []


@check("approach_lights", "Runway ends with approach lights but without REIL or high-intensity edge lights")
def approach_lights(ctx, opt):
    """WED: 'MIRL will be increased to HIRL by X-Plane 12 due to approach light presence' and
    'Rwy has Approach lights, but missing some or all REIL'."""
    out = []
    for rw in ctx.apt.runways:
        if rw["kind"] != "land":
            continue
        ends = [e for e in rw["ends"] if e.get("approach")]
        if not ends:
            continue
        name = f"{rw['ends'][0]['name']}/{rw['ends'][1]['name']}"
        if rw.get("edge_lights", 0) < 3:
            out.append(f"runway {name}: approach lights need high-intensity edge lights (3, now {rw.get('edge_lights', 0)})")
        bad = [e["name"] for e in ends if not e.get("reil")]
        if bad:
            out.append(f"runway {name}: end(s) {', '.join(bad)} have approach lights but no REIL")
    return out


@lru_cache(maxsize=256)
def _fac_heights(asset: str) -> tuple:
    """Wall heights a facade supports, from its FLOOR names (h_4m, h_6m...); () when not given."""
    p = _fac_files().get(asset)
    try:
        hs = {float(m.group(1)) for l in open(p, encoding="latin-1")
              if (m := re.match(r"FLOOR\s+h_(\d+(?:\.\d+)?)m", l))}
    except (OSError, TypeError):
        return ()
    return tuple(sorted(hs))


@check("facade_height", "Facade heights the asset does not have",
       tolerance_m="allowed difference from a supported height (default 0.6)")
def facade_height(ctx, opt):
    """WED: 'Facade height not close to actual supported heights. Closest supported is N'."""
    tol = float(opt.get("tolerance_m", 0.6))
    bad: dict = {}
    for f in ctx.dsf.polygons:
        hs = _fac_heights(f.asset) if f.kind == "fac" else ()
        height = float(f.param) if hs else 0.0
        if not hs or min(abs(h - height) for h in hs) <= tol:
            continue
        near = min(hs, key=lambda h: abs(h - height))
        key = f"{f.asset.rsplit('/', 1)[-1]} at {height:g} m (use {near:g})"
        bad[key] = bad.get(key, 0) + 1
    return [f"{sum(bad.values())} facade(s) with an unsupported height: "
            + ", ".join(f"{n}x {k}" for k, n in list(bad.items())[:6])] if bad else []
