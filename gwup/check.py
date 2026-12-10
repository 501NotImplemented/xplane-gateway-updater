"""Pre-validation against Gateway rules, run before WED's own (mandatory) validation.

It catches the common rejection reasons early; it never replaces WED > Validate with
the "Airport Scenery Gateway" export target.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import aptdat, config, dsftxt, library, rules

ICAO_RE = re.compile(r"^[A-Z]{4}$")


def _inside(pt: tuple[float, float], ring: list[tuple[float, float]]) -> bool:
    y, x = pt
    inside = False
    n = len(ring)
    for i in range(n):
        y1, x1 = ring[i]
        y2, x2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            if x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-15) + x1:
                inside = not inside
    return inside


def _dist_to_ring(pt, ring) -> float:
    lat0, lon0 = pt
    best = float("inf")
    pts = [aptdat.to_xy(la, lo, lat0, lon0) for la, lo in ring]
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy or 1e-12
        t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / L2))
        best = min(best, ((x1 + t * dx) ** 2 + (y1 + t * dy) ** 2) ** 0.5)
    return best


def run(icao: str, source: str = "work") -> dict:
    icao = icao.upper()
    folder = config.airport_dir(icao) / source
    errors: list[str] = []
    warnings: list[str] = []
    dat = folder / f"{icao}.dat"
    if not dat.exists():
        raise SystemExit(f"{dat} not found: run gwup fetch {icao} (or gwup new {icao}) first")
    text = dat.read_text(encoding="utf-8", errors="replace")
    bad_version = aptdat.version_line_problem(text)
    if bad_version:
        errors.append(f"[apt-version-line] {bad_version}")
    apts = aptdat.parse(text)
    if len(apts) != 1:
        errors.append(f"expected exactly 1 airport in {dat.name}, found {len(apts)}")
    apt = apts[0]
    dsf = dsftxt.load(folder / f"{icao}.txt")

    # --- files: nothing custom may ship
    extra = [p.name for p in folder.iterdir() if p.name not in (f"{icao}.dat", f"{icao}.txt")]
    if extra:
        warnings.append(f"extra files in {source}/ are ignored and must not be uploaded: {extra}")

    # --- identity & metadata
    if apt.icao != icao:
        errors.append(f"airport ID in apt.dat is {apt.icao!r}, expected {icao!r}")
    if len(apt.name) > 40 or not apt.name:
        errors.append("airport name must be 1..40 characters")
    for key in ("city", "country", "datum_lat", "datum_lon"):
        if not apt.meta.get(key):
            warnings.append(f"1302 metadata '{key}' is missing")
    if ICAO_RE.match(icao) and not apt.meta.get("icao_code") and not apt.meta.get("local_code"):
        warnings.append("1302 icao_code is missing")
    if re.match(r"^[A-Z]{3} ", apt.meta.get("country", "")) is None and apt.meta.get("country"):
        warnings.append("1302 country should look like 'UKR Ukraine' (ISO3166 alpha-3 + name)")

    # --- library assets (Laminar only)
    cls = library.classify(dsf.assets())   # findings come from rule library-assets (rules/library-assets.md)
    if dsf.raster_defs:
        errors.append("DSF contains raster data (orthophoto/terrain) - not allowed")
    for o in dsf.objects:
        where = f"{o.asset} at {o.lat:.6f},{o.lon:.6f}"
        if o.mode == "OBJECT_MSL":
            errors.append(f"object {where} uses set_MSL - not allowed on Gateway")
        elif o.mode == "OBJECT_AGL" and abs(o.msl or 0) > 100:
            errors.append(f"object {where} has set_AGL {o.msl} m (Gateway limit +/-100 m)")
    agl = [o for o in dsf.objects if o.mode == "OBJECT_AGL"]
    if agl:
        warnings.append(f"{len(agl)} object(s) use set_AGL within +/-100 m (WED warns; acceptable)")
    for nd in dsf.network_defs:
        if nd not in library.BUILTIN_OK:
            errors.append(f"road network {nd} not allowed (only lib/g10/roads.net, roads_EU.net)")

    # --- boundary
    bnds = [r for c in apt.boundaries for r in c.rings[:1] if len(r) >= 3]
    if apt.runways and not bnds:
        errors.append("airport has runways but no boundary (130)")
    for ring in bnds:
        for a, b in zip(ring, ring[1:] + ring[:1]):
            if aptdat.dist_m(a, b) < 30:
                warnings.append(f"boundary segment shorter than 30 m near {a[0]:.6f},{a[1]:.6f} "
                                "(WED flags these; bezier nodes may be fine)")
                break

    def inside_any(pt, tol=0.0):
        return any(_inside(pt, r) or (tol and _dist_to_ring(pt, r) <= tol) for r in bnds)

    if bnds:
        for rw in apt.runways:
            for end in rw["ends"]:
                if not inside_any(end["pos"], 5):
                    errors.append(f"runway end {end['name']} is outside the boundary")
        for c in apt.pavements:
            for la, lo in (c.rings[0] if c.rings else []):
                if not inside_any((la, lo), 10):
                    errors.append(f"pavement '{c.name or '(unnamed)'}' extends outside the boundary")
                    break
        for s in apt.startups:
            if not inside_any(s["pos"], 5):
                errors.append(f"ramp start '{s['name']}' is outside the boundary")

    # --- ramp starts
    names = [s["name"] for s in apt.startups]
    dups = {n for n in names if names.count(n) > 1}
    if dups:
        errors.append(f"duplicate ramp start names: {sorted(dups)}")
    if any(not n.strip() for n in names):
        errors.append("ramp start without a name")
    for i, a in enumerate(apt.startups):
        for b in apt.startups[i + 1:]:
            if aptdat.dist_m(a["pos"], b["pos"]) < 5:
                warnings.append(f"ramp starts '{a['name']}' and '{b['name']}' are < 5 m apart")

    # --- taxi network
    if apt.taxi_edges:
        missing = {e[k] for e in apt.taxi_edges for k in ("a", "b") if e[k] not in apt.taxi_nodes}
        if missing:
            errors.append(f"taxi edges reference unknown nodes: {sorted(missing)[:10]}")
        parent = {n: n for n in apt.taxi_nodes}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for e in apt.taxi_edges:
            if e["a"] in parent and e["b"] in parent:
                parent[find(e["a"])] = find(e["b"])
        comps = {find(n) for n in parent}
        if len(comps) > 1:
            warnings.append(f"taxi network has {len(comps)} disconnected parts")
        used = {e[k] for e in apt.taxi_edges for k in ("a", "b")}
        orphan = [n for n in apt.taxi_nodes if n not in used]
        if orphan:
            warnings.append(f"{len(orphan)} taxi node(s) not connected to any edge")
        for e in apt.taxi_edges:
            if e["type"] == "runway" and not re.match(r"^\d{2}[LRCWT]?/\d{2}[LRCWT]?", e["name"] or ""):
                warnings.append(f"runway taxi edge named {e['name']!r}; expected e.g. '13/31'")
                break
            if e["type"] in ("taxiway", "taxiway_A", "taxiway_B", "taxiway_C", "taxiway_D", "taxiway_E",
                             "taxiway_F") and len(e["name"]) > 8:
                warnings.append(f"taxi route name {e['name']!r} is long; use short names like 'A1'")
                break
    elif apt.runways and any(r["surface"] in ("asphalt", "concrete") for r in apt.runways):
        warnings.append("no ATC taxi network - AI traffic cannot taxi")

    if apt.unknown_codes:
        warnings.append(f"unrecognised apt.dat row codes: {apt.unknown_codes}")

    # --- moderator rules (most frequent decline reasons), see gwup/rules.py
    meta_p = config.airport_dir(icao) / "gateway.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else None
    e2, w2 = rules.run(apt, dsf, meta)
    errors += e2
    warnings += w2
    return {"errors": errors, "warnings": warnings, "assets": {k: len(v) for k, v in cls.items()}}


def format_report(res: dict) -> str:
    out = [f"Errors: {len(res['errors'])}, warnings: {len(res['warnings'])}, assets: {res['assets']}"]
    out += [f"  ERROR   {e}" for e in res["errors"]]
    out += [f"  WARNING {w}" for w in res["warnings"]]
    return "\n".join(out)
