"""What X-Plane's own (default) scenery would show on the airport.

Moderators fly the submission with no add-ons installed, so they see Laminar's global
scenery: its forests (.for), autogen (.ags/.agb) and road network. Laminar's tiles were cut
along the airport boundaries known when the global scenery was built; wherever the
submission's boundary, pavement or buildings now differ, default trees, houses and roads
appear on the airport unless an exclusion zone removes them.

This module reads the default tile(s) directly from
<X-Plane>/Global Scenery/X-Plane 12 Global Scenery/Earth nav data (streamed through DSFTool,
nothing is stored), so installed add-ons (Global Forests, simHeaven, orthos...) play no part.
"""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .. import config
from .geometry import Frame, _runway_rect

RES = 2.0                      # metres per mask pixel
MARGIN = (0.004, 0.006)        # lat/lon margin around the airport


def _tile_name(lat: int, lon: int) -> tuple[str, str]:
    def f(v, w):
        return f"{'+' if v >= 0 else '-'}{abs(v):0{w}d}"
    return f"{f(lat // 10 * 10, 2)}{f(lon // 10 * 10, 3)}", f"{f(lat, 2)}{f(lon, 3)}.dsf"


def tile_dsfs(s, w, n, e) -> list[Path]:
    root = config.XPLANE_ROOT / "Global Scenery" / "X-Plane 12 Global Scenery" / "Earth nav data"
    out = []
    for la in range(math.floor(s), math.floor(n) + 1):
        for lo in range(math.floor(w), math.floor(e) + 1):
            folder, name = _tile_name(la, lo)
            p = root / folder / name
            if p.exists():
                out.append(p)
    return out


def tile_lines(dsf: Path):
    """Stream DSFTool's text of a default tile line by line (nothing is written to disk)."""
    exe = config.DSFTOOL_EXE
    if not exe:
        raise RuntimeError("DSFTool not found (set dsftool_exe / GWUP_DSFTOOL_EXE)")
    p = subprocess.Popen([str(exe), "--dsf2text", str(dsf), "-"], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
    try:
        yield from p.stdout
    finally:
        p.stdout.close()
        p.wait()

def read_default(s, w, n, e) -> dict:
    """Forest / autogen / facade polygons and road segments of the default scenery that reach
    into a bbox (by extent, so a large forest wrapping the whole bbox is kept too)."""
    def inb(pts):
        las = [p[0] for p in pts]
        los = [p[1] for p in pts]
        return min(las) <= n and max(las) >= s and min(los) <= e and max(los) >= w
    res = {"forests": [], "autogen": [], "facades": [], "roads": [], "tiles": []}
    for dsf in tile_dsfs(s, w, n, e):
        res["tiles"].append(dsf.name)
        defs, cur, ring, seg = [], None, None, None
        for line in tile_lines(dsf):
            k = line[:6]
            if k == "POLYGO":
                if line.startswith("POLYGON_DEF"):
                    defs.append(line.split(None, 1)[1].strip())
                elif ring is not None and line.startswith("POLYGON_POINT"):
                    v = line.split()
                    ring.append((float(v[2]), float(v[1])))
            elif k == "BEGIN_":
                if line.startswith("BEGIN_POLYGON"):
                    cur = {"asset": defs[int(line.split()[1])], "rings": []}
                elif line.startswith("BEGIN_WINDING"):
                    ring = []
                elif line.startswith("BEGIN_SEGMENT"):
                    v = line.split()
                    seg = [(float(v[5]), float(v[4]))]
            elif k == "END_WI" and cur is not None:
                cur["rings"].append(ring)
                ring = None
            elif k == "END_PO" and cur is not None:
                a = cur["asset"]
                kind = ("forests" if a.endswith(".for") else "autogen" if a.endswith((".ags", ".agb", ".agp"))
                        else "facades" if a.endswith(".fac") else None)
                allpts = [p for r in cur["rings"] for p in r]
                if kind and allpts and inb(allpts):
                    res[kind].append(cur)
                cur = None
            elif k == "SHAPE_" and seg is not None:
                v = line.split()
                seg.append((float(v[2]), float(v[1])))
            elif k == "END_SE" and seg is not None:
                v = line.split()
                seg.append((float(v[3]), float(v[2])))
                if inb(seg):
                    res["roads"].append(seg)
                seg = None
    return res


class _Canvas:
    def __init__(self, s, w, n, e):
        self.fr = Frame((s + n) / 2, (w + e) / 2)
        self.x0, self.y0 = self.fr.xy((s, w))
        self.x1, self.y1 = self.fr.xy((n, e))
        self.W = int((self.x1 - self.x0) / RES) + 1
        self.H = int((self.y1 - self.y0) / RES) + 1

    def mask(self):
        return Image.new("1", (self.W, self.H), 0)

    def px(self, p):
        x, y = self.fr.xy(p)
        return (x - self.x0) / RES, (self.y1 - y) / RES

    def poly(self, m, ring, v=1):
        if len(ring) >= 3:
            ImageDraw.Draw(m).polygon([self.px(p) for p in ring], fill=v)

    def fill(self, m, rings):
        """Even-odd fill of all windings into mask m (OR). Default-tile .ags/.agb polygons are not
        'first ring = outer, rest = holes': one polygon holds many separate blocks (CCW) with
        holes (CW) in any order, e.g. a 2 km industrial block whose first ring is a 15 m hole."""
        acc = None
        for r in rings:
            if len(r) < 3:
                continue
            one = self.mask()
            self.poly(one, r)
            acc = one if acc is None else ImageChops.logical_xor(acc, one)
        if acc is not None:
            m.paste(acc, mask=acc)

    def line(self, m, pts, width_m):
        ImageDraw.Draw(m).line([self.px(p) for p in pts], fill=1, width=max(1, round(width_m / RES)))

    def latlon(self, cx, cy):
        X, Y = self.x0 + cx * RES, self.y1 - cy * RES
        return (self.fr.lat0 + Y / 111320,
                self.fr.lon0 + X / (111320 * math.cos(math.radians(self.fr.lat0))))


def _and(a, b):
    return ImageChops.logical_and(a, b)


def _count(m) -> int:
    """Set pixels of a mode-'1' mask. Pillow 12 stores fill=1 as value 1, not 255, so
    histogram()[255] counts nothing (every Forests/Roads zone looked useless in v0.2.0)."""
    h = m.histogram()
    return sum(h[1:])


def _not(a):
    return ImageChops.invert(a.convert("L")).convert("1")


def _erode(m, metres):
    k = 2 * max(1, round(metres / RES)) + 1
    return m.convert("L").filter(ImageFilter.MinFilter(k)).convert("1")


def spots(cv: _Canvas, m, min_m2: float) -> list[tuple[float, float, float]]:
    """Connected areas of a mask: [(m2, lat, lon)], largest first."""
    box = m.getbbox()
    if not box:
        return []
    pix, seen, out = m.load(), set(), []
    for y in range(box[1], box[3]):
        for x in range(box[0], box[2]):
            if not pix[x, y] or (x, y) in seen:
                continue
            stack, cnt, sx, sy = [(x, y)], 0, 0, 0
            seen.add((x, y))
            while stack:
                cx, cy = stack.pop()
                cnt, sx, sy = cnt + 1, sx + cx, sy + cy
                for q in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= q[0] < cv.W and 0 <= q[1] < cv.H and pix[q] and q not in seen:
                        seen.add(q)
                        stack.append(q)
            area = cnt * RES * RES
            if area >= min_m2:
                out.append((area, *cv.latlon(sx / cnt, sy / cnt)))
    return sorted(out, reverse=True)


def analyse(apt, dsf, edge_m: float = 6.0) -> dict:
    """Masks of what the default scenery would show on the airport (see module doc)."""
    bnd = [r for c in apt.boundaries for r in c.rings[:1] if len(r) >= 3]
    pts = [p for r in bnd for p in r] or [e["pos"] for rw in apt.runways for e in rw["ends"]]
    if not pts:
        return {}
    s, n = min(p[0] for p in pts) - MARGIN[0], max(p[0] for p in pts) + MARGIN[0]
    w, e = min(p[1] for p in pts) - MARGIN[1], max(p[1] for p in pts) + MARGIN[1]
    default = read_default(s, w, n, e)
    if not default["tiles"]:
        raise RuntimeError("default scenery tile not found under Global Scenery")
    cv = _Canvas(s, w, n, e)

    inside = cv.mask()
    for r in bnd:
        cv.poly(inside, r)
    built = cv.mask()                       # pavement, runways, buildings, objects
    for c in apt.pavements:
        if c.rings:
            cv.poly(built, c.rings[0])
            for h in c.rings[1:]:
                cv.poly(built, h, 0)
    d = ImageDraw.Draw(built)
    for rw in apt.runways:
        d.polygon([((x - cv.x0) / RES, (cv.y1 - y) / RES) for x, y in _runway_rect(cv.fr, rw)], fill=1)
    for p in dsf.polygons:
        if p.asset.endswith(".fac") and p.rings:
            if re.search(r"fenc|wall|jetway", p.asset, re.I):     # open (line) facades
                cv.line(built, p.rings[0], 2)
            else:
                cv.poly(built, p.rings[0])
    for o in dsf.objects:                                         # ~8 m footprint
        if "/terrain_FX/" in o.asset:     # flat ground decals (lawn tracks...): trees beside them are fine
            continue
        cx, cy = cv.px((o.lat, o.lon))
        r = 8 / RES
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=1)

    excl = {}
    for kind, (ew, es, ee, en) in dsf.exclusion_boxes():
        cv.poly(excl.setdefault(kind, cv.mask()), [(es, ew), (es, ee), (en, ee), (en, ew)])

    def shown(kind_polys, excl_kind):
        m = cv.mask()
        for p in kind_polys:
            cv.fill(m, p["rings"])
        ex = excl.get(excl_kind)
        return _and(m, _not(ex)) if ex else m

    forest = shown(default["forests"], "for")
    obj_boxes = [b for k, b in dsf.exclusion_boxes() if k in ("obj", "fac")]
    autogen = cv.mask()
    for p in default["autogen"]:
        if not vertex_excluded(p, obj_boxes):
            cv.fill(autogen, p["rings"])
    roads = cv.mask()
    for sg in default["roads"]:
        cv.line(roads, sg, 8)
    if "net" in excl:
        roads = _and(roads, _not(excl["net"]))
    core = _erode(inside, edge_m)           # ignore slivers along the boundary line itself
    # forest_on_built: only inside the boundary - objects on the boundary line must not
    # report the default forest just outside it (real trees there are none of our business)
    return {"canvas": cv, "tiles": default["tiles"], "inside": inside, "built": built,
            "forest_on_built": _and(_and(forest, built), inside), "forest_inside": _and(forest, core),
            # the boundary does not exclude anything at runtime (Laminar only cut tiles along the
            # boundaries known at build time), so autogen inside it is shown - XUK0057 was
            # declined three times for it
            "autogen_on_built": _and(_and(autogen, built), _not(inside)),
            "autogen_inside": _and(autogen, core),
            "roads_on_built": _and(roads, built)}


def vertex_excluded(poly: dict, boxes) -> bool:
    """True when an Objects/Facades exclusion removes this default autogen/facade polygon.

    X-Plane 12 drops a whole .ags/.agb/.fac polygon when at least ONE of its vertices lies in
    an obj/fac zone, and keeps all of it otherwise - however much of it the zone covers.
    Verified in a vanilla sim at XUK0057 (2026-12-09): 12 zones covering the pad left the
    plant's ind_low_broken_3.ags warehouse standing on it; one zone reaching a single vertex
    99 m away removed the whole polygon (about 1 km2)."""
    for ring in poly["rings"]:
        for la, lo in ring:
            for w, s, e, n in boxes:
                if s <= la <= n and w <= lo <= e:
                    return True
    return False


def _area_m2(rings) -> float:
    """Even-odd area of a multi-ring polygon (outer CCW positive, holes CW negative)."""
    tot = 0.0
    for r in rings:
        if len(r) < 3:
            continue
        k = math.cos(math.radians(r[0][0])) * 111320.0
        a = 0.0
        for (la1, lo1), (la2, lo2) in zip(r, r[1:] + r[:1]):
            a += lo1 * k * la2 * 111320.0 - lo2 * k * la1 * 111320.0
        tot += a / 2
    return abs(tot)


# exclusion type -> what of the default tile it removes ('lin', 'pol', 'str', 'bch' are not judged)
_EXCL_TARGETS = {"for": ("forests",), "obj": ("autogen", "facades"), "fac": ("autogen", "facades"),
                 "net": ("roads",)}


def exclusion_use(dsf, min_m2: float = 20.0) -> list[dict]:
    """For every exclusion zone: how much default forest/autogen/facade/road it removes.

    [{"kind": "for", "box": (w, s, e, n), "m2": removed area, "useless": bool}] - a zone is
    useless when it removes (almost) nothing. Moderators decline such zones ("Exclusions are
    not required"): X-Plane's tile was already cut along the airport, so blanket zones over
    the runway and apron only add clutter. Forests and roads are cut by area; autogen and
    facades go whole or not at all (vertex_excluded), so an obj/fac zone that covers autogen
    without reaching one of its vertices removes nothing."""
    boxes = [(k, b) for k, b in dsf.exclusion_boxes() if k in _EXCL_TARGETS]
    if not boxes:
        return []
    s = min(b[1] for _, b in boxes); n = max(b[3] for _, b in boxes)
    w = min(b[0] for _, b in boxes); e = max(b[2] for _, b in boxes)
    default = read_default(s, w, n, e)
    if not default["tiles"]:
        raise RuntimeError("default scenery tile not found under Global Scenery")
    cv = _Canvas(s - 0.0005, w - 0.0007, n + 0.0005, e + 0.0007)
    masks = {"forests": cv.mask()}
    for p in default["forests"]:
        cv.fill(masks["forests"], p["rings"])
    masks["roads"] = cv.mask()
    for sg in default["roads"]:
        cv.line(masks["roads"], sg, 8)
    out = []
    for kind, (bw, bs, be, bn) in boxes:
        if kind in ("obj", "fac"):
            m2 = sum(_area_m2(p["rings"]) for t in ("autogen", "facades") for p in default[t]
                     if vertex_excluded(p, [(bw, bs, be, bn)]))
        else:
            x0, y0 = cv.px((bn, bw))
            x1, y1 = cv.px((bs, be))
            crop = (int(x0), int(y0), int(math.ceil(x1)) + 1, int(math.ceil(y1)) + 1)
            m2 = sum(_count(masks[t].crop(crop)) for t in _EXCL_TARGETS[kind]) * RES * RES
        out.append({"kind": kind, "box": (bw, bs, be, bn), "m2": m2, "useless": m2 < min_m2})
    return out


def image(res: dict, path: Path) -> Path:
    """Red: default forest on the airport; orange: autogen/roads on pavement; grey: pavement."""
    cv = res["canvas"]
    base = Image.new("RGB", (cv.W, cv.H), (0, 0, 0))
    base.paste((40, 40, 80), mask=res["inside"])
    base.paste((110, 110, 110), mask=res["built"])
    base.paste((200, 0, 0), mask=res["forest_inside"])
    base.paste((255, 60, 60), mask=res["forest_on_built"])
    base.paste((255, 160, 0), mask=ImageChops.logical_or(res["autogen_on_built"], res["roads_on_built"]))
    base.save(path)
    return path
