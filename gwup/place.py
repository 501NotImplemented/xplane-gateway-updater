"""Add, move or remove DSF objects in work/<ICAO>.txt using sheet pixel coordinates.

Spec strings: "x,y,heading x,y,heading ..." (pixels on an imagery sheet, heading in
degrees true, the direction the model's nose points). Existing objects are referred to
by their index oN as drawn on overlays.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from . import aptdat, config, imagery, library, objshape


def _objects_lines(lines: list[str]) -> list[int]:
    return [i for i, l in enumerate(lines) if re.match(r"^\s*OBJECT(_MSL|_AGL)?\s", l)]


def parse_spec(s: str) -> list[tuple[float, float, float]]:
    out = []
    for tok in s.replace(";", " ").split():
        x, y, h = (float(v) for v in tok.split(","))
        out.append((x, y, h % 360))
    return out


def apply(icao: str, set_name: str, sheet: str, asset: str,
          targets: list[tuple[float, float, float]], reuse: list[int] | None = None,
          remove: list[int] | None = None, center: bool = False) -> dict:
    """Place `asset` at targets. Objects listed in `reuse` (same asset) are moved to the
    nearest targets first; remaining targets become new objects; `remove` deletes objects.
    center=True: each target is where the middle of the model's footprint should be (read the
    vehicle's / aircraft's centre off the imagery); otherwise it is the model's origin, which
    for static aircraft is the nose gear."""
    if library.load().get(asset) != "public":
        raise ValueError(f"{asset} is not a public Laminar library path")
    p = config.airport_dir(icao) / "work" / f"{icao}.txt"
    lines = p.read_text(encoding="utf-8").splitlines()
    obj_lines = _objects_lines(lines)
    defs = [l.split(None, 1)[1].strip() for l in lines if l.startswith("OBJECT_DEF ")]
    if asset in defs:
        def_idx = defs.index(asset)
    else:
        last_def = max(i for i, l in enumerate(lines) if l.startswith(("OBJECT_DEF", "PROPERTY")))
        lines.insert(last_def + 1, f"OBJECT_DEF {asset}")
        def_idx = len(defs)
        obj_lines = _objects_lines(lines)
    if center:   # targets are footprint centres: shift each to the model's origin
        ext = objshape.extent(asset)
        if not ext:
            raise ValueError(f"no mesh for {asset}; --center needs a plain .obj")
        sh = next(s for s in imagery.load_index(icao, set_name)["sheets"] if s["id"] == sheet)
        cx, cz = (ext[0] + ext[1]) / 2 / sh["m_per_px"], (ext[2] + ext[3]) / 2 / sh["m_per_px"]
        moved_t = []
        for x, y, h in targets:
            c, s = math.cos(math.radians(h)), math.sin(math.radians(h))
            moved_t.append((x - (cx * c - cz * s), y - (cx * s + cz * c), h))
        targets = moved_t
    pts = [(*imagery.px2ll(icao, set_name, sheet, x, y), h) for x, y, h in targets]

    moved, free = [], list(range(len(pts)))
    for idx in reuse or []:
        tok = lines[obj_lines[idx]].split()
        if tok[0] != "OBJECT":
            raise ValueError(f"o{idx} is {tok[0]} (set_MSL/AGL); move it by hand")
        if defs[int(tok[1])] != asset:
            raise ValueError(f"o{idx} is {defs[int(tok[1])]}, not {asset}")
        cur = (float(tok[3]), float(tok[2]))
        if not free:
            break
        j = min(free, key=lambda k: aptdat.dist_m(cur, pts[k][:2]))
        free.remove(j)
        la, lo, h = pts[j]
        lines[obj_lines[idx]] = f"OBJECT {tok[1]} {lo:.9f} {la:.9f} {h:.2f}"
        moved.append((idx, round(aptdat.dist_m(cur, (la, lo)), 1)))
    new_lines = [f"OBJECT {def_idx} {pts[j][1]:.9f} {pts[j][0]:.9f} {pts[j][2]:.2f}" for j in free]
    insert_at = (obj_lines[-1] + 1) if obj_lines else len(lines)
    lines[insert_at:insert_at] = new_lines
    for idx in sorted(remove or [], reverse=True):
        del lines[_objects_lines(lines)[idx]]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"moved": moved, "added": len(new_lines), "removed": len(remove or [])}
