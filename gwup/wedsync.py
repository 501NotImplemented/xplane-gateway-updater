"""Carry WED-only additions (Airport > Mow Grass) from a saved, validated earth.wed.xml into work/.

Mow Grass is a WED function, so its result exists only in earth.wed.xml. Copying it into
work/<ICAO>.txt by hand changes the work hash and used to force one more import/validate round,
although WED had already validated exactly that content. wed_sync() merges the terrain_FX
placements and the polygon/facade nodes the user moved in WED; every other difference is refused, and
each remaining point and object of work/ is compared with the project, so that work/ really equals it.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from . import dsftxt

FX_PREFIX = "lib/airport/ground/terrain_FX/"


@dataclass
class FxContent:
    objects: list[tuple[str, float, float, float]] = field(default_factory=list)   # asset, lon, lat, hdg
    # asset, texture heading, rings of (lon, lat, ctrl_lon, ctrl_lat)
    polygons: list[tuple[str, float, list[list[tuple[float, float, float, float]]]]] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    lines: list[tuple[str, list[tuple[float, float]]]] = field(default_factory=list)  # unsupported: asset, (lon, lat)s
    other_objects: int = 0          # non-terrain_FX object placements (sanity check against work)


def read_fx(xml_path: Path) -> FxContent:
    root = ET.parse(xml_path).getroot()
    byid = {o.get("id"): o for o in root.iter("object")}
    out = FxContent()

    def kids(o):
        ch = o.find("children")
        return [byid[c.get("id")] for c in ch] if ch is not None else []

    def points(o):
        own = o.find("point")
        here = [(float(own.get("longitude")), float(own.get("latitude")))] if own is not None else []
        return here + [p for k in kids(o) for p in points(k)]

    for o in root.iter("object"):
        cls = o.get("class")
        if cls == "WED_ObjPlacement":
            res = o.find("obj_placement").get("resource")
            if not res.startswith(FX_PREFIX):
                out.other_objects += 1
                continue
            pt = o.find("point")
            out.objects.append((res, float(pt.get("longitude")), float(pt.get("latitude")),
                                float(pt.get("heading", "0"))))
        elif cls == "WED_PolygonPlacement":
            pp = o.find("polygon_placement")
            res = pp.get("resource")
            if not res.startswith(FX_PREFIX):
                continue
            rings = []
            for ring in kids(o):
                pts = []
                for n in kids(ring):
                    p = n.find("point")
                    la, lo = float(p.get("latitude")), float(p.get("longitude"))
                    pts.append((lo, la, lo + float(p.get("ctrl_longitude_hi", "0")),
                                la + float(p.get("ctrl_latitude_hi", "0"))))
                rings.append(pts)
            out.polygons.append((res, float(pp.get("heading", "0")), rings))
        elif cls in ("WED_LinePlacement", "WED_StringPlacement", "WED_ForestPlacement"):
            res = (o.find("line_placement") if o.find("line_placement") is not None else
                   o.find("string_placement") if o.find("string_placement") is not None else
                   o.find("forest_placement"))
            if res is not None and (res.get("resource") or "").startswith(FX_PREFIX):
                out.unsupported.append(res.get("resource"))
                out.lines.append((res.get("resource"), points(o)))
    return out


def merge(txt: str, fx: FxContent) -> str:
    """Append the placements to a DSF text; existing definition indices stay unchanged."""
    lines = txt.rstrip("\n").split("\n")
    odefs = [l.split(None, 1)[1] for l in lines if l.startswith("OBJECT_DEF ")]
    pdefs = [l.split(None, 1)[1] for l in lines if l.startswith("POLYGON_DEF ")]
    new_o = [a for a in dict.fromkeys(o[0] for o in fx.objects) if a not in odefs]
    new_p = [a for a in dict.fromkeys(p[0] for p in fx.polygons) if a not in pdefs]
    odefs += new_o
    pdefs += new_p

    def insert_after_last(prefix: str, new: list[str], fallback: str) -> None:
        idx = [i for i, l in enumerate(lines) if l.startswith(prefix)]
        if not idx:
            idx = [i for i, l in enumerate(lines) if l.startswith(fallback)]
        at = (idx[-1] + 1) if idx else len(lines)
        lines[at:at] = new

    insert_after_last("OBJECT_DEF ", [f"OBJECT_DEF {a}" for a in new_o], "PROPERTY ")
    insert_after_last("POLYGON_DEF ", [f"POLYGON_DEF {a}" for a in new_p], "OBJECT_DEF ")
    body = [f"OBJECT {odefs.index(a)} {lo:.9f} {la:.9f} {h:.2f}" for a, lo, la, h in fx.objects]
    for a, hdg, rings in fx.polygons:
        # DSF stores the heading as an integer; DSFTool silently drops the polygon if it is fractional
        body.append(f"BEGIN_POLYGON {pdefs.index(a)} {round(hdg) % 360} 4")
        for ring in rings:
            body.append("BEGIN_WINDING")
            body += [f"POLYGON_POINT {lo:.9f} {la:.9f} {clo:.9f} {cla:.9f}" for lo, la, clo, cla in ring]
            body.append("END_WINDING")
        body.append("END_POLYGON")
    return "\n".join(lines + body) + "\n"


NODE_CLASSES = ("WED_SimpleBoundaryNode", "WED_SimpleBezierBoundaryNode", "WED_FacadeNode",
                "WED_TextureNode", "WED_TextureBezierNode")   # texture nodes: UV orthophotos (landing T)
_IGNORED = ("WED_Select", "WED_KeyObjects")
TOL = 2e-9          # degrees; both files carry 9 decimals


def _objects(xml_path: Path) -> dict:
    return {o.get("id"): o for o in ET.parse(xml_path).getroot().iter("object")}


def _name(o) -> str:
    h = o.find("hierarchy")
    return h.get("name", "") if h is not None else ""


def _resource(o) -> str:
    return next((e.get("resource") for e in o if e.get("resource")), "")


def _fx_ids(objs: dict) -> set:
    """terrain_FX placements with everything below them, and the groups that hold nothing else."""
    kids = {i: [c.get("id") for c in (o.find("children") if o.find("children") is not None else ())]
            for i, o in objs.items()}
    out: set = set()

    def take(i):
        out.add(i)
        for k in kids.get(i, ()):
            take(k)
    for i, o in objs.items():
        if _resource(o).startswith(FX_PREFIX):
            take(i)
    grown = True
    while grown:
        grown = False
        for i, o in objs.items():
            if i not in out and o.get("class") == "WED_Group" and kids[i] and all(k in out for k in kids[i]):
                out.add(i)
                grown = True
    return out


def moved_nodes(imported: Path, saved: Path) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Polygon/facade nodes moved in WED since the import: [((lon, lat) before, (lon, lat) now)].
    Raises ValueError for any other change outside terrain_FX."""
    a, b = _objects(imported), _objects(saved)
    fa, fb = _fx_ids(a), _fx_ids(b)
    moves, other = [], []
    for i in sorted((a.keys() - fa) ^ (b.keys() - fb)):
        o = b.get(i) if i in b else a[i]
        if o.get("class") not in _IGNORED:
            other.append(f"{'added' if i in b else 'removed'} {o.get('class')} {_name(o)}")

    def flat(o, fx):
        d = {("parent",): o.get("parent_id")}
        for e in o:
            if e.tag == "children":
                d[("children",)] = tuple(c.get("id") for c in e if c.get("id") not in fx)
            elif e.tag != "viewers":
                d.update({(e.tag, k): v for k, v in e.attrib.items()})
                if len(e):
                    d[(e.tag, "/")] = b"".join(ET.tostring(c).strip() for c in e)
        return d
    for i in a.keys() & b.keys():
        if i in fa or i in fb or a[i].get("class") in _IGNORED:
            continue
        x, y = flat(a[i], fa), flat(b[i], fb)
        diff = {k for k in x.keys() | y.keys() if x.get(k) != y.get(k)} - {("airport", "scenery_id")}
        if not diff:
            continue
        if diff <= {("point", "latitude"), ("point", "longitude")} and b[i].get("class") in NODE_CLASSES:
            moves.append(tuple((float(d[("point", "longitude")]), float(d[("point", "latitude")])) for d in (x, y)))
        else:
            other.append(f"changed {b[i].get('class')} {_name(b[i])}: {sorted('.'.join(k) for k in diff)}")
    if other:
        raise ValueError("WED holds changes that cannot be carried over automatically - put them into work/ "
                         "and re-import:\n  " + "\n  ".join(other[:20]))
    return moves


def apply_moves(txt: str, moves) -> str:
    """Move the matching POLYGON_POINTs; a bezier control point travels with its node."""
    lines = txt.split("\n")
    pts = [(n, [float(v) for v in l.split()[1:]]) for n, l in enumerate(lines) if l.startswith("POLYGON_POINT ")]
    for (lo0, la0), (lo1, la1) in moves:
        hit = [(n, v) for n, v in pts if abs(v[0] - lo0) < TOL and abs(v[1] - la0) < TOL]
        if len(hit) != 1:
            raise ValueError(f"node {la0:.9f} {lo0:.9f} moved in WED matches {len(hit)} points in work - "
                             "carry it over by hand and re-import")
        n, v = hit[0]
        new = [lo1, la1]
        if len(v) == 4:
            new += [v[2] + lo1 - lo0, v[3] + la1 - la0]
        elif len(v) != 2:
            raise ValueError(f"node {la0:.9f} {lo0:.9f}: cannot move a point with {len(v)} values")
        lines[n] = "POLYGON_POINT " + " ".join(f"{c:.9f}" for c in new)
    return "\n".join(lines)


def differences(xml_path: Path, txt: str) -> list[str]:
    """Nodes and objects present in only one of the WED project and the DSF text (terrain_FX left out)."""
    objs = _objects(xml_path)
    fx = _fx_ids(objs)
    node, obj = [], []
    for i, o in objs.items():
        if i in fx:
            continue
        pt = o.find("point")
        if o.get("class") in NODE_CLASSES:
            up = objs.get(o.get("parent_id"))
            while up is not None and not _resource(up):
                up = objs.get(up.get("parent_id"))
            if up is not None:               # nodes of apt.dat shapes have no resource above them
                node.append((float(pt.get("longitude")), float(pt.get("latitude"))))
        elif o.get("class") == "WED_ObjPlacement":
            obj.append((float(pt.get("longitude")), float(pt.get("latitude"))))
    w_node, w_obj, skip, last, first = [], [], False, None, 0
    work = dsftxt.parse(txt)
    for l in txt.split("\n"):
        f = l.split()
        if l.startswith("BEGIN_POLYGON "):
            skip = work.polygon_defs[int(f[1])].startswith(FX_PREFIX)
            last = None
        elif l.startswith("BEGIN_WINDING"):
            last = None
            first = len(w_node)
        elif l.startswith("END_WINDING") and not skip:
            if len(w_node) - first > 1 and w_node[-1] == w_node[first]:
                w_node.pop()                 # the doubled point may also span the ring's start
        elif l.startswith("POLYGON_POINT ") and not skip:
            pt = (float(f[1]), float(f[2]))
            if pt != last:                   # a split bezier is a doubled point in DSF, one node in WED
                w_node.append(pt)
            last = pt
        elif l.startswith("OBJECT ") and not work.object_defs[int(f[1])].startswith(FX_PREFIX):
            w_obj.append((float(f[2]), float(f[3])))

    def unmatched(p, q, what):
        """points of p without a partner in q, each partner used once"""
        grid: dict = {}
        for lo, la in q:
            grid.setdefault((round(lo, 7), round(la, 7)), []).append((lo, la))
        out = []
        for lo, la in p:
            near = [(k, c) for dx in (0, -1e-7, 1e-7) for dy in (0, -1e-7, 1e-7)
                    for k in [(round(round(lo, 7) + dx, 7), round(round(la, 7) + dy, 7))]
                    for c in grid.get(k, ()) if abs(c[0] - lo) < TOL and abs(c[1] - la) < TOL]
            if near:
                grid[near[0][0]].remove(near[0][1])
            else:
                out.append(f"{what} {la:.9f} {lo:.9f}")
        return out
    return (unmatched(node, w_node, "node only in WED:") + unmatched(w_node, node, "node only in work:")
            + unmatched(obj, w_obj, "object only in WED:") + unmatched(w_obj, obj, "object only in work:"))


def drop_existing(fx: FxContent, work: dsftxt.DsfText) -> None:
    """Take the terrain_FX that work/ already holds (the author's sign bases, paths...) out of fx, so only what
    WED added stays. Raises ValueError when work has terrain_FX that the WED project does not."""
    def same(a, b):
        # unique points: the import merges the doubled nodes of a split bezier into one
        pa, pb = sorted(set(a[1])), sorted(set(b[1]))
        return a[0] == b[0] and len(pa) == len(pb) and all(
            abs(p[0] - q[0]) < TOL and abs(p[1] - q[1]) < TOL for p, q in zip(pa, pb))

    have = [(o.asset, [(o.lon, o.lat)]) for o in work.objects if o.asset.startswith(FX_PREFIX)]
    have += [(p.asset, [(lo, la) for ring in p.rings for la, lo in ring])
             for p in work.polygons if p.asset.startswith(FX_PREFIX)]

    def new(items, key):
        out = []
        for it in items:
            hit = next((n for n, h in enumerate(have) if same(key(it), h)), None)
            if hit is None:
                out.append(it)
            else:
                have.pop(hit)
        return out
    fx.objects = new(fx.objects, lambda o: (o[0], [(o[1], o[2])]))
    fx.polygons = new(fx.polygons, lambda p: (p[0], [q[:2] for ring in p[2] for q in ring]))
    fx.lines = new(fx.lines, lambda l: l)
    fx.unsupported = [a for a, _ in fx.lines]
    if have:
        raise ValueError(f"{len(have)} terrain_FX placement(s) of work are missing or moved in WED "
                         f"(e.g. {have[0][0]}) - remove them from work, or restore them in WED")


def wed_sync(xml_path: Path, txt_path: Path, imported: Path | None = None) -> tuple[int, int, int]:
    """Merge terrain_FX and, given the project as imported, moved polygon/facade nodes from earth.wed.xml
    into work's DSF text. Returns (objects, polygons) added and nodes moved.
    Raises ValueError when the merge would not be faithful; work is then left unchanged."""
    fx = read_fx(xml_path)
    txt = txt_path.read_text(encoding="utf-8") if txt_path.exists() else ""
    work = dsftxt.parse(txt)
    drop_existing(fx, work)
    if fx.unsupported:
        raise ValueError(f"terrain_FX lines/strings/forests are not supported yet: {sorted(set(fx.unsupported))}")
    other = sum(not o.asset.startswith(FX_PREFIX) for o in work.objects)
    if fx.other_objects != other:
        raise ValueError(f"earth.wed.xml has {fx.other_objects} non-terrain_FX objects, work has "
                         f"{other}: WED holds other changes - carry them over by hand and re-import")
    moves = moved_nodes(imported, xml_path) if imported is not None else []
    txt = apply_moves(txt, moves)
    left = differences(xml_path, txt)
    if left:
        raise ValueError(f"{len(left)} point(s) differ between WED and work - carry them over by hand and "
                         "re-import:\n  " + "\n  ".join(left[:20]))
    if not fx.objects and not fx.polygons and not moves:
        return 0, 0, 0
    merged = merge(txt, fx)
    back = dsftxt.parse(merged)
    if [o.asset for o in back.objects[len(work.objects):]] != [o[0] for o in fx.objects] or \
            [p.asset for p in back.polygons[len(work.polygons):]] != [p[0] for p in fx.polygons]:
        raise ValueError("merge check failed - work left unchanged")
    txt_path.write_text(merged, encoding="utf-8")
    return len(fx.objects), len(fx.polygons), len(moves)
