"""Carry WED-only additions (Airport > Mow Grass) from a saved, validated earth.wed.xml into work/.

Mow Grass is a WED function, so its result exists only in earth.wed.xml. Copying it into
work/<ICAO>.txt by hand changes the work hash and used to force one more import/validate round,
although WED had already validated exactly that content. wed_sync() merges the terrain_FX
placements and, when nothing else differs, records that work/ now equals the validated project.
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
    other_objects: int = 0          # non-terrain_FX object placements (sanity check against work)


def read_fx(xml_path: Path) -> FxContent:
    root = ET.parse(xml_path).getroot()
    byid = {o.get("id"): o for o in root.iter("object")}
    out = FxContent()

    def kids(o):
        ch = o.find("children")
        return [byid[c.get("id")] for c in ch] if ch is not None else []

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
        body.append(f"BEGIN_POLYGON {pdefs.index(a)} {hdg:g} 4")
        for ring in rings:
            body.append("BEGIN_WINDING")
            body += [f"POLYGON_POINT {lo:.9f} {la:.9f} {clo:.9f} {cla:.9f}" for lo, la, clo, cla in ring]
            body.append("END_WINDING")
        body.append("END_POLYGON")
    return "\n".join(lines + body) + "\n"


def wed_sync(xml_path: Path, txt_path: Path) -> tuple[int, int]:
    """Merge terrain_FX from earth.wed.xml into work's DSF text. Returns (objects, polygons) added.
    Raises ValueError when the merge would not be faithful."""
    fx = read_fx(xml_path)
    if fx.unsupported:
        raise ValueError(f"terrain_FX lines/strings/forests are not supported yet: {sorted(set(fx.unsupported))}")
    txt = txt_path.read_text(encoding="utf-8") if txt_path.exists() else ""
    work = dsftxt.parse(txt)
    if any(a.startswith(FX_PREFIX) for a in work.assets()):
        raise ValueError("work already has terrain_FX assets - nothing to sync (remove them from work, "
                         "or delete the Terrain FX group in WED, if they must be replaced)")
    if fx.other_objects != len(work.objects):
        raise ValueError(f"earth.wed.xml has {fx.other_objects} non-terrain_FX objects, work has "
                         f"{len(work.objects)}: WED holds other changes - carry them over by hand and re-import")
    if not fx.objects and not fx.polygons:
        return 0, 0
    merged = merge(txt, fx)
    back = dsftxt.parse(merged)
    got = sorted(a for a in (o.asset for o in back.objects) if a.startswith(FX_PREFIX))
    if got != sorted(o[0] for o in fx.objects) or \
            sum(p.asset.startswith(FX_PREFIX) for p in back.polygons) != len(fx.polygons):
        raise ValueError("merge check failed - work left unchanged")
    txt_path.write_text(merged, encoding="utf-8")
    return len(fx.objects), len(fx.polygons)
