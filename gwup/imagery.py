"""Satellite sheets for tracing, with the current layout drawn on top.

Imagery: ESRI World Imagery, the same source WED offers under View > Slippy Map
(and the one Gateway moderators point artists to). Tiles are cached locally and only
used as a tracing reference; nothing from the imagery is ever packaged or uploaded.

A "set" is a grid of sheets (PNG/JPG <= ~1400 px so they can be inspected visually)
plus index.json with the georeference of every sheet. Pixel coordinates in commands
are local to a sheet (origin top-left).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

from . import aptdat, config, dsftxt

TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
TILE = 256
_session = requests.Session()
_session.headers["User-Agent"] = config.USER_AGENT


# --- Web Mercator ---------------------------------------------------------------------

def ll2g(lat: float, lon: float, z: int) -> tuple[float, float]:
    n = TILE * 2 ** z
    x = (lon + 180.0) / 360.0 * n
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    return x, y


def g2ll(x: float, y: float, z: int) -> tuple[float, float]:
    n = TILE * 2 ** z
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lat, lon


def metres_per_px(lat: float, z: int) -> float:
    return 156543.03392 * math.cos(math.radians(lat)) / 2 ** z


def _tile(z: int, x: int, y: int) -> Image.Image:
    p = config.CACHE_DIR / "tiles" / "esri" / str(z) / str(x) / f"{y}.jpg"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(4):
            try:
                r = _session.get(TILE_URL.format(z=z, x=x, y=y), timeout=30)
                r.raise_for_status()
                p.write_bytes(r.content)
                break
            except requests.RequestException:
                if attempt == 3:
                    return Image.new("RGB", (TILE, TILE), (40, 40, 40))
                time.sleep(1.5 * (attempt + 1))
    try:
        return Image.open(p).convert("RGB")
    except OSError:
        p.unlink(missing_ok=True)
        return Image.new("RGB", (TILE, TILE), (40, 40, 40))


def render(gx0: int, gy0: int, w: int, h: int, z: int) -> Image.Image:
    img = Image.new("RGB", (w, h))
    for ty in range(gy0 // TILE, (gy0 + h - 1) // TILE + 1):
        for tx in range(gx0 // TILE, (gx0 + w - 1) // TILE + 1):
            img.paste(_tile(z, tx, ty), (tx * TILE - gx0, ty * TILE - gy0))
    return img


# --- sets & sheets --------------------------------------------------------------------

def set_dir(icao: str, name: str) -> Path:
    return config.airport_dir(icao) / "imagery" / name


def load_index(icao: str, name: str) -> dict:
    return json.loads((set_dir(icao, name) / "index.json").read_text(encoding="utf-8"))


def auto_zoom(bb: tuple[float, float, float, float], max_px: int) -> int:
    s, w, n, e = bb
    for z in range(19, 10, -1):
        x0, y0 = ll2g(n, w, z)
        x1, y1 = ll2g(s, e, z)
        if max(x1 - x0, y1 - y0) <= max_px:
            return z
    return 11


def make_set(icao: str, name: str, bb: tuple[float, float, float, float], zoom: int,
             sheet_px: int = 1400, overlap: int = 120) -> dict:
    s, w, n, e = bb
    x0, y0 = (int(v) for v in ll2g(n, w, zoom))
    x1, y1 = (int(math.ceil(v)) for v in ll2g(s, e, zoom))
    step = sheet_px - overlap
    out = set_dir(icao, name)
    out.mkdir(parents=True, exist_ok=True)
    sheets = []
    rows = max(1, math.ceil((y1 - y0 - overlap) / step))
    cols = max(1, math.ceil((x1 - x0 - overlap) / step))
    for r in range(rows):
        for c in range(cols):
            gx, gy = x0 + c * step, y0 + r * step
            sw, sh = min(sheet_px, x1 - gx), min(sheet_px, y1 - gy)
            sid = f"r{r}c{c}"
            render(gx, gy, sw, sh, zoom).save(out / f"{sid}.jpg", quality=90)
            lat_c, _ = g2ll(gx + sw / 2, gy + sh / 2, zoom)
            sheets.append({"id": sid, "gx": gx, "gy": gy, "w": sw, "h": sh,
                           "m_per_px": round(metres_per_px(lat_c, zoom), 4)})
    idx = {"icao": icao, "set": name, "zoom": zoom, "bbox": bb, "sheets": sheets,
           "imagery": "ESRI World Imagery (tracing reference only)"}
    (out / "index.json").write_text(json.dumps(idx, indent=2), encoding="utf-8")
    return idx


def _sheet(idx: dict, sid: str) -> dict:
    for s in idx["sheets"]:
        if s["id"] == sid:
            return s
    raise KeyError(f"sheet {sid} not in set {idx['set']}")


def px2ll(icao: str, set_name: str, sid: str, x: float, y: float) -> tuple[float, float]:
    idx = load_index(icao, set_name)
    s = _sheet(idx, sid)
    return g2ll(s["gx"] + x, s["gy"] + y, idx["zoom"])


def ll2px(icao: str, set_name: str, sid: str, lat: float, lon: float) -> tuple[float, float]:
    idx = load_index(icao, set_name)
    s = _sheet(idx, sid)
    gx, gy = ll2g(lat, lon, idx["zoom"])
    return gx - s["gx"], gy - s["gy"]


# --- overlay --------------------------------------------------------------------------

COL = {
    "boundary": (0, 230, 255), "pavement": (255, 215, 0), "runway": (255, 40, 40),
    "line": (255, 255, 255), "taxi": (255, 0, 220), "startup": (255, 140, 0),
    "sign": (255, 255, 120), "object": (60, 255, 60), "fac": (255, 120, 40),
    "for": (30, 200, 60), "lin": (80, 160, 255), "pol": (190, 120, 255), "str": (80, 220, 220),
    "grid": (255, 255, 255),
}


def _font(size: int):
    for f in ("C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _runway_poly(rw: dict) -> list[tuple[float, float]]:
    (la1, lo1), (la2, lo2) = rw["ends"][0]["pos"], rw["ends"][1]["pos"]
    x, y = aptdat.to_xy(la2, lo2, la1, lo1)
    L = math.hypot(x, y) or 1.0
    nx, ny = -y / L * rw["width"] / 2, x / L * rw["width"] / 2
    pts_xy = [(nx, ny), (x + nx, y + ny), (x - nx, y - ny), (-nx, -ny)]
    k = math.cos(math.radians(la1))
    return [(la1 + math.degrees(py / aptdat.EARTH_M),
             lo1 + math.degrees(px / (aptdat.EARTH_M * k))) for px, py in pts_xy]


def draw_layout(img: Image.Image, to_px, apt: aptdat.Airport, dsf: dsftxt.DsfText,
                labels: bool = True, m_per_px: float = 0.5) -> Image.Image:
    detail = m_per_px <= 0.8   # object dots/labels only where they can be told apart
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = _font(13)

    def line(pts, col, width=2, closed=False, alpha=230):
        p = [to_px(la, lo) for la, lo in pts]
        if closed and p:
            p = p + p[:1]
        if len(p) >= 2:
            d.line(p, fill=col + (alpha,), width=width)

    for poly in dsf.polygons:
        kind = poly.kind if poly.kind in COL else "pol"
        # forest param = density + 256 * fill mode (0 area, 1 line, 2 individual trees)
        mode = int(float(poly.param)) // 256 if kind == "for" and poly.param.replace(".", "").isdigit() else 0
        for ring in poly.rings:
            if mode == 2:
                for la, lo in ring:
                    x, y = to_px(la, lo)
                    d.ellipse((x - 2, y - 2, x + 2, y + 2), outline=COL["for"] + (220,))
            else:
                line(ring, COL[kind], 2, closed=kind in ("pol", "fac") or (kind == "for" and mode == 0),
                     alpha=200)
    for c in apt.pavements:
        for ring in c.rings:
            line(ring, COL["pavement"], 2, closed=True)
        if labels and c.rings and c.name:
            la, lo = c.centroid()
            d.text(to_px(la, lo), c.name[:24], fill=COL["pavement"] + (255,), font=f)
    for c in apt.lines:
        for ring, closed in zip(c.rings, c.closed):
            line(ring, COL["line"], 1, closed=closed, alpha=170)
    for c in apt.boundaries:
        for ring in c.rings:
            line(ring, COL["boundary"], 3, closed=True)
    for rw in apt.runways:
        line(_runway_poly(rw), COL["runway"], 3, closed=True)
        if labels:
            for end in rw["ends"]:
                d.text(to_px(*end["pos"]), end["name"], fill=COL["runway"] + (255,), font=f)
    for e in apt.taxi_edges:
        a, b = apt.taxi_nodes.get(e["a"]), apt.taxi_nodes.get(e["b"])
        if a and b:
            line([a["pos"], b["pos"]], COL["taxi"], 2, alpha=200)
    for s in apt.startups:
        x, y = to_px(*s["pos"])
        d.ellipse((x - 4, y - 4, x + 4, y + 4), outline=COL["startup"] + (255,), width=2)
    for s in apt.signs:
        x, y = to_px(*s["pos"])
        d.rectangle((x - 3, y - 3, x + 3, y + 3), fill=COL["sign"] + (255,))
    r = 4 if detail else 1.5
    if detail:   # real plan-view footprints (origin != centre: aircraft origin is the nose gear)
        from . import objshape
        for o in dsf.objects:
            x, y = to_px(o.lat, o.lon)
            if -200 < x < base.width + 200 and -200 < y < base.height + 200:
                objshape.paste(layer, o.asset, x, y, o.heading, m_per_px, (255, 230, 60))
    r = 2.5 if detail else 1.5
    for i, o in enumerate(dsf.objects):
        x, y = to_px(o.lat, o.lon)
        d.ellipse((x - r, y - r, x + r, y + r), fill=COL["object"] + (255,))
        if labels and detail:
            d.text((x + 5, y - 7), f"o{i}", fill=COL["object"] + (255,), font=f)
    return Image.alpha_composite(base, layer)


def draw_grid(img: Image.Image, step: int = 100) -> Image.Image:
    """Pixel rulers so positions can be read off the picture."""
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = _font(12)
    w, h = base.size
    for x in range(0, w, step):
        d.line([(x, 0), (x, h)], fill=COL["grid"] + (45,), width=1)
        d.text((x + 2, 2), str(x), fill=(255, 255, 255, 255), font=f, stroke_width=2, stroke_fill=(0, 0, 0, 255))
    for y in range(0, h, step):
        d.line([(0, y), (w, y)], fill=COL["grid"] + (45,), width=1)
        d.text((2, y + 2), str(y), fill=(255, 255, 255, 255), font=f, stroke_width=2, stroke_fill=(0, 0, 0, 255))
    return Image.alpha_composite(base, layer)


def overlay_set(icao: str, set_name: str, source: str = "work", labels: bool = True) -> list[Path]:
    idx = load_index(icao, set_name)
    folder = config.airport_dir(icao) / source
    apt = aptdat.load(folder / f"{icao}.dat")
    dsf = dsftxt.load(folder / f"{icao}.txt")
    out = []
    for s in idx["sheets"]:
        img = Image.open(set_dir(icao, set_name) / f"{s['id']}.jpg")

        def to_px(la, lo, s=s):
            gx, gy = ll2g(la, lo, idx["zoom"])
            return gx - s["gx"], gy - s["gy"]

        res = draw_grid(draw_layout(img, to_px, apt, dsf, labels, s["m_per_px"]))
        p = set_dir(icao, set_name) / f"{s['id']}_{source}.png"
        res.convert("RGB").save(p)
        out.append(p)
    return out


def airport_bbox(icao: str, margin_m: float = 150.0, source: str = "work") -> tuple[float, float, float, float]:
    folder = config.airport_dir(icao) / source
    apt = aptdat.load(folder / f"{icao}.dat")
    dsf = dsftxt.load(folder / f"{icao}.txt")
    pts = apt.all_points() + [o.pos for o in dsf.objects]
    pts += [p for poly in dsf.polygons for r in poly.rings for p in r]
    return aptdat.bbox(pts, margin_m)
