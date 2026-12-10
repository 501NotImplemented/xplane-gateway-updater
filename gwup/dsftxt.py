"""DSF overlay text (DSFTool / Gateway ICAO.txt) reader."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class DsfObject:
    asset: str
    lon: float
    lat: float
    heading: float
    msl: float | None = None      # height for OBJECT_MSL / OBJECT_AGL
    mode: str = "OBJECT"          # OBJECT | OBJECT_MSL | OBJECT_AGL

    @property
    def pos(self) -> tuple[float, float]:
        return (self.lat, self.lon)


@dataclass
class DsfPolygon:
    asset: str
    param: str
    rings: list[list[tuple[float, float]]] = field(default_factory=list)  # (lat, lon)
    depth: int = 2                 # coordinates per point declared in BEGIN_POLYGON (2, 3 or 4)
    point_coords: list[int] = field(default_factory=list)  # coordinates actually given per point

    @property
    def kind(self) -> str:
        return self.asset.rsplit(".", 1)[-1].lower()


@dataclass
class DsfText:
    properties: list[tuple[str, str]] = field(default_factory=list)
    object_defs: list[str] = field(default_factory=list)
    polygon_defs: list[str] = field(default_factory=list)
    network_defs: list[str] = field(default_factory=list)
    raster_defs: list[str] = field(default_factory=list)
    objects: list[DsfObject] = field(default_factory=list)
    polygons: list[DsfPolygon] = field(default_factory=list)
    has_network: bool = False
    network_points: list[tuple[float, float]] = field(default_factory=list)  # (lat, lon)

    def assets(self) -> set[str]:
        return {o.asset for o in self.objects} | {p.asset for p in self.polygons}

    def exclusions(self) -> list[tuple[str, str]]:
        return [(k, v) for k, v in self.properties if k.startswith("sim/exclude_")]

    def exclusion_boxes(self, kind: str | None = None) -> list[tuple[str, tuple[float, float, float, float]]]:
        """[(type, (west, south, east, north))]; kind e.g. 'net' for sim/exclude_net."""
        out = []
        for k, v in self.exclusions():
            typ = k.split("sim/exclude_", 1)[1]
            if kind and typ != kind:
                continue
            try:
                w, s, e, n = (float(x) for x in v.split("/"))
            except ValueError:
                continue
            out.append((typ, (w, s, e, n)))
        return out


def _is_num(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def parse(text: str) -> DsfText:
    d = DsfText()
    lines = text.splitlines()
    # Definitions may come after their use (WED's Gateway .txt), so collect them first.
    for raw in lines:
        t = raw.split()
        if not t:
            continue
        k = t[0]
        if k == "OBJECT_DEF":
            d.object_defs.append(" ".join(t[1:]))
        elif k == "POLYGON_DEF":
            d.polygon_defs.append(" ".join(t[1:]))
        elif k == "NETWORK_DEF":
            d.network_defs.append(" ".join(t[1:]))
        elif k == "RASTER_DEF":
            d.raster_defs.append(" ".join(t[1:]))
    poly: DsfPolygon | None = None
    ring: list[tuple[float, float]] | None = None
    for raw in lines:
        t = raw.split()
        if not t:
            continue
        k = t[0]
        if k == "PROPERTY":
            d.properties.append((t[1], " ".join(t[2:])))
        elif k in ("OBJECT", "OBJECT_MSL", "OBJECT_AGL"):
            idx = int(t[1])
            if k == "OBJECT":
                d.objects.append(DsfObject(d.object_defs[idx], float(t[2]), float(t[3]), float(t[4])))
            else:  # OBJECT_MSL/AGL <def> <lon> <lat> <height> <heading>
                d.objects.append(DsfObject(d.object_defs[idx], float(t[2]), float(t[3]), float(t[5]),
                                           float(t[4]), k))
        elif k == "BEGIN_POLYGON":
            poly = DsfPolygon(d.polygon_defs[int(t[1])], t[2],
                              depth=int(t[3]) if len(t) > 3 and t[3].isdigit() else 2)
            d.polygons.append(poly)
        elif k == "BEGIN_WINDING" and poly is not None:
            ring = []
            poly.rings.append(ring)
        elif k == "POLYGON_POINT" and ring is not None:
            ring.append((float(t[2]), float(t[1])))
            poly.point_coords.append(len(t) - 1)
        elif k == "END_WINDING":
            ring = None
        elif k == "END_POLYGON":
            poly = None
        elif k in ("BEGIN_SEGMENT", "END_SEGMENT", "SHAPE_POINT", "BEGIN_SEGMENT_CURVED",
                   "END_SEGMENT_CURVED", "SHAPE_POINT_CURVED"):
            d.has_network = True
            # BEGIN_SEGMENT t s node lon lat el | END_SEGMENT node lon lat el | SHAPE_POINT lon lat el
            nums = [float(x) for x in t[1:] if _is_num(x)]
            if k.startswith("BEGIN") and len(nums) >= 5:
                d.network_points.append((nums[4], nums[3]))
            elif k.startswith("END") and len(nums) >= 3:
                d.network_points.append((nums[2], nums[1]))
            elif k.startswith("SHAPE") and len(nums) >= 2:
                d.network_points.append((nums[1], nums[0]))
    return d


def load(path: Path | None) -> DsfText:
    if path is None or not Path(path).exists():
        return DsfText()
    return parse(Path(path).read_text(encoding="utf-8", errors="replace"))
