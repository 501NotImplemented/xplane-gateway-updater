"""Plan-view silhouettes of Laminar library objects, for drawing real footprints on sheets.

A library path (lib/...) is resolved through Resources/default scenery/*/library.txt to the
first real .obj file; its triangles are projected from above (OBJ x = right, -z = forward /
north at heading 0) and drawn once into a sprite whose centre is the object's origin.
Static aircraft have their origin at the nose gear, so a dot on the nose is NOT a correct
placement - the footprint shows where the model really ends up.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import config, library


@lru_cache(maxsize=1)
def _real_paths() -> dict[str, list[Path]]:
    """Virtual path -> every .obj it may resolve to (EXPORT_EXTEND lines add random variants,
    e.g. fighter_a is an F-15EX or an F/A-18E)."""
    out: dict[str, list[Path]] = {}
    for lib in sorted(config.DEFAULT_SCENERY.glob("*/library.txt")):
        for raw in lib.read_text(encoding="utf-8", errors="replace").splitlines():
            t = raw.split()
            if not t or t[0] not in library.EXPORT_KEYS or t[0].startswith("EXPORT_EXCLUDE"):
                continue
            vp = library._virtual_path(t)
            if vp and len(t) >= 3 and t[-1].lower().endswith(".obj"):
                p = lib.parent / t[-1]
                if p not in out.setdefault(vp, []):
                    out[vp].append(p)
    return out


@lru_cache(maxsize=256)
def _mesh(p: Path) -> tuple:
    vt, idx = [], []
    with open(p, encoding="latin-1") as f:
        for line in f:
            if line.startswith("VT"):
                v = line.split()
                vt.append((float(v[1]), float(v[3]), float(v[2])))
            elif line.startswith("IDX"):
                idx.extend(int(i) for i in line.split()[1:])
    tris = []
    for k in range(0, len(idx) - 2, 3):
        a, b, c = idx[k:k + 3]
        if max(a, b, c) < len(vt):
            t = (vt[a], vt[b], vt[c])
            if max(abs(v[2]) for v in t) < 0.25:   # flat on the ground: shadow / decal plane
                continue
            tris.append(tuple(v[:2] for v in t))
    return tuple(tris)


@lru_cache(maxsize=512)
def triangles(asset: str) -> tuple[tuple[tuple[float, float], ...], ...] | None:
    """[(x, z) x3] triangles in metres - the union of all variants the path may show - or None
    if it is not a plain OBJ (agp, fac, ...)."""
    tris = []
    for p in _real_paths().get(asset, []):
        if p.exists():
            tris.extend(_mesh(p))
    return tuple(tris) or None


@lru_cache(maxsize=512)
def sprite(asset: str, m_per_px: float) -> Image.Image | None:
    """Square RGBA mask of the silhouette at heading 0; the centre pixel is the origin."""
    tris = triangles(asset)
    if not tris:
        return None
    r = max(math.hypot(x, z) for t in tris for x, z in t)
    half = int(r / m_per_px) + 2
    im = Image.new("L", (2 * half + 1, 2 * half + 1), 0)
    d = ImageDraw.Draw(im)
    for t in tris:
        d.polygon([(half + x / m_per_px, half + z / m_per_px) for x, z in t], fill=255)
    return im


def extent(asset: str) -> tuple[float, float, float, float] | None:
    """(x_min, x_max, z_min, z_max) in metres; -z is the nose / front."""
    tris = triangles(asset)
    if not tris:
        return None
    xs = [x for t in tris for x, _ in t]
    zs = [z for t in tris for _, z in t]
    return min(xs), max(xs), min(zs), max(zs)


def cells(asset: str, east: float, north: float, heading: float, res: float = 0.5) -> set | None:
    """Ground cells (res-metre grid, shared by all objects) covered by the object's plan view."""
    sp = sprite(asset, res)
    if sp is None:
        return None
    rot = sp.rotate(-heading, resample=Image.NEAREST)
    half = sp.width // 2
    ox, oy = round(east / res) - half, round(-north / res) - half
    w = rot.width
    return {(ox + i % w, oy + i // w) for i, v in enumerate(rot.getdata()) if v}


def paste(layer: Image.Image, asset: str, x: float, y: float, heading: float, m_per_px: float,
          colour=(60, 255, 60)) -> bool:
    """Draw the footprint of `asset` with its origin at sheet pixel (x, y). False if unknown."""
    sp = sprite(asset, round(m_per_px, 3))
    if sp is None:
        return False
    rot = sp.rotate(-heading, resample=Image.NEAREST)   # PIL turns counter-clockwise
    edge = rot.filter(ImageFilter.FIND_EDGES)
    half = sp.width // 2
    pos = (int(round(x)) - half, int(round(y)) - half)
    layer.paste(Image.new("RGBA", rot.size, colour + (60,)), pos, rot)
    layer.paste(Image.new("RGBA", rot.size, colour + (255,)), pos, edge)
    return True
