"""What X-Plane's own (default) scenery would show on the airport.

Moderators fly the submission with no add-ons installed, so they see Laminar's global
scenery: its forests (.for), autogen (.ags/.agb) and road network. Laminar's tiles were cut
along the airport boundaries known when the global scenery was built; wherever the
submission's boundary, pavement or buildings now differ, default trees, houses and roads
appear on the airport unless an exclusion zone removes them.

This module reads the default tile(s) directly from
<X-Plane>/Global Scenery/X-Plane 12 Global Scenery/Earth nav data (converted once with
DSFTool, cached), so installed add-ons (Global Forests, simHeaven, orthos...) play no part.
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


def tile_text(dsf: Path) -> Path:
    """DSFTool text of a default tile, cached until the tile changes (X-Plane update)."""
    cache = config.CACHE_DIR / "default_scenery"
    cache.mkdir(parents=True, exist_ok=True)
    out = cache / (dsf.stem + ".txt")
    stamp = cache / (dsf.stem + ".stamp")
    key = f"{dsf.stat().st_size} {dsf.stat().st_mtime_ns}"
    if out.exists() and stamp.exists() and stamp.read_text() == key:
        return out
    exe = config.DSFTOOL_EXE
    if not exe:
        raise RuntimeError("DSFTool not found (set dsftool_exe / GWUP_DSFTOOL_EXE)")
    subprocess.run([str(exe), "--dsf2text", str(dsf), str(out)], check=True,
                   capture_output=True, timeout=600)
    stamp.write_text(key)
    return out


def read_default(s, w, n, e) -> dict:
    """Forest / autogen polygons and road segments of the default scenery inside a bbox."""
    inb = lambda la, lo: s <= la <= n and w <= lo <= e  # noqa: E731
    res = {"forests": [], "autogen": [], "roads": [], "tiles": []}
    for dsf in tile_dsfs(s, w, n, e):
        res["tiles"].append(dsf.name)
        defs, cur, ring, seg = [], None, None, None
        with open(tile_text(dsf), encoding="utf-8", errors="replace") as f:
            for line in f:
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
                    kind = "forests" if a.endswith(".for") else "autogen" if a.endswith((".ags", ".agb", ".agp")) else None
                    if kind and cur["rings"] and any(inb(*p) for p in cur["rings"][0]):
                        res[kind].append(cur)
                    cur = None
                elif k == "SHAPE_" and seg is not None:
                    v = line.split()
                    seg.append((float(v[2]), float(v[1])))
                elif k == "END_SE" and seg is not None:
                    v = line.split()
                    seg.append((float(v[3]), float(v[2])))
                    if any(inb(*p) for p in seg):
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

    def line(self, m, pts, width_m):
        ImageDraw.Draw(m).line([self.px(p) for p in pts], fill=1, width=max(1, round(width_m / RES)))

    def latlon(self, cx, cy):
        X, Y = self.x0 + cx * RES, self.y1 - cy * RES
        return (self.fr.lat0 + Y / 111320,
                self.fr.lon0 + X / (111320 * math.cos(math.radians(self.fr.lat0))))


def _and(a, b):
    return ImageChops.logical_and(a, b)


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
        cx, cy = cv.px((o.lat, o.lon))
        r = 8 / RES
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=1)

    excl = {}
    for kind, (ew, es, ee, en) in dsf.exclusion_boxes():
        cv.poly(excl.setdefault(kind, cv.mask()), [(es, ew), (es, ee), (en, ee), (en, ew)])

    def shown(kind_polys, excl_kind):
        m = cv.mask()
        for p in kind_polys:
            cv.poly(m, p["rings"][0])
            for h in p["rings"][1:]:
                cv.poly(m, h, 0)
        ex = excl.get(excl_kind)
        return _and(m, _not(ex)) if ex else m

    forest = shown(default["forests"], "for")
    autogen = shown(default["autogen"], "obj")
    roads = cv.mask()
    for sg in default["roads"]:
        cv.line(roads, sg, 8)
    if "net" in excl:
        roads = _and(roads, _not(excl["net"]))
    core = _erode(inside, edge_m)           # ignore slivers along the boundary line itself
    return {"canvas": cv, "tiles": default["tiles"], "inside": inside, "built": built,
            "forest_on_built": _and(forest, built), "forest_inside": _and(forest, core),
            "autogen_on_built": _and(_and(autogen, built), _not(inside)),
            "roads_on_built": _and(roads, built)}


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
