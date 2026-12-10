"""Seed a brand-new Gateway airport (one with no scenery on the Gateway yet).

Data, best source first:
- runway thresholds, threshold elevations, displaced thresholds: X-Plane CIFP
  (`Custom Data/CIFP/<ID>.dat`, then `Resources/default data/CIFP/<ID>.dat`) - the same
  data WED validates runway ends against;
- name, city, IATA/local codes, runway width/surface/lighting, frequencies, elevation:
  OurAirports (public domain, https://ourairports.com/data/), cached locally;
- Gateway airport list: is the ID already there (awaiting scenery) and its metadata;
  the Gateway 'country' value is copied from the nearest Gateway airport with that
  metadata (same ISO country in OurAirports);
- user arguments (--lat/--lon/--name/...) override or fill gaps.

The boundary is a placeholder rectangle around the runways; `check` refuses it until it is
traced on imagery. Nothing else is invented: aprons, taxiways, ATC network, objects are
drawn from ESRI imagery afterwards, as for an update.
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import time
from pathlib import Path

import requests

from . import aptdat, config, gateway

OA_BASE = "https://davidmegginson.github.io/ourairports-data"
OA_FILES = ("airports.csv", "runways.csv", "airport-frequencies.csv")
SURFACE = [  # OurAirports free-text surface -> apt.dat surface code
    (r"asp|bit|tar|macadam|paved|blacktop", "1"), (r"con|pem|cement", "2"),
    (r"gr[as]|turf|gra|sod|grs", "3"), (r"dirt|earth|soil|clay|sand|ground", "4"),
    (r"grv|gravel|crush|stone|rock|coral|cinder|lat", "5"), (r"water", "13"),
    (r"snow|ice", "14"),
]
FREQ_CODE = [  # OurAirports type -> apt.dat 1050..1056 (8.33 kHz format)
    (r"atis|awos|asos", "1050"), (r"ctaf|unic|afis|a/g|radio|info|mf|cl", "1051"),
    (r"del|clnc|cld", "1052"), (r"gnd|ground|apron|ramp", "1053"), (r"twr|tower", "1054"),
    (r"app|arr|radar|cntr|ctr", "1055"), (r"dep", "1056"),
]
SEED_MARGIN_M = 150.0


# --- data sources -----------------------------------------------------------------

def _oa_dir() -> Path:
    d = config.get("cache_dir") / "ourairports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _oa_csv(name: str, max_age_days: float = 30) -> list[dict]:
    p = _oa_dir() / name
    if not p.exists() or time.time() - p.stat().st_mtime > max_age_days * 86400:
        r = requests.get(f"{OA_BASE}/{name}", headers={"User-Agent": config.USER_AGENT}, timeout=180)
        r.raise_for_status()
        p.write_bytes(r.content)
    return list(csv.DictReader(io.StringIO(p.read_text(encoding="utf-8", errors="replace"))))


def ourairports(ident: str) -> dict | None:
    ident = ident.upper()
    apt = None
    for row in _oa_csv("airports.csv"):
        if ident in (row.get("ident", "").upper(), row.get("icao_code", "").upper(),
                     row.get("gps_code", "").upper(), row.get("local_code", "").upper()):
            apt = row
            if row.get("ident", "").upper() == ident or row.get("icao_code", "").upper() == ident:
                break
    if not apt:
        return None
    ref = apt["ident"]
    apt["runways"] = [r for r in _oa_csv("runways.csv") if r["airport_ident"] == ref and r.get("closed") != "1"]
    apt["frequencies"] = [f for f in _oa_csv("airport-frequencies.csv") if f["airport_ident"] == ref]
    return apt


def _dms(tok: str) -> float:
    """CIFP 'N49253193' / 'E031591034' -> decimal degrees."""
    hemi, d = tok[0], tok[1:]
    deg_len = 2 if hemi in "NS" else 3
    deg, mins, secs = int(d[:deg_len]), int(d[deg_len:deg_len + 2]), int(d[deg_len + 2:]) / 100.0
    v = deg + mins / 60 + secs / 3600
    return -v if hemi in "SW" else v


def cifp_runways(ident: str) -> dict[str, dict]:
    """{'14': {'pos': (lat, lon), 'elev_ft': 374, 'displaced_ft': 0}, ...}"""
    root = config.get("xplane_root")
    for p in (root / "Custom Data" / "CIFP" / f"{ident}.dat",
              root / "Resources" / "default data" / "CIFP" / f"{ident}.dat"):
        if p.exists():
            out = {}
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.startswith("RWY:"):
                    continue
                f = [x.strip() for x in line[4:].split(";")[0].split(",")]
                loc = line.split(";")[1].split(",")
                name = f[0][2:] if f[0].startswith("RW") else f[0]
                out[name] = {"pos": (_dms(loc[0].strip()), _dms(loc[1].strip())),
                             "elev_ft": int(f[3] or 0) if len(f) > 3 and f[3].isdigit() else None,
                             "displaced_ft": int(loc[2].strip() or 0) if len(loc) > 2 and loc[2].strip().isdigit() else 0}
            return out
    return {}


def gateway_listing(ident: str) -> dict | None:
    # gateway.airport() turns a 404 into SystemExit (fine for fetch); here a 404 just means
    # "awaiting scenery" or an unknown ID, so call the API directly.
    try:
        return gateway._get(f"airport/{ident.upper()}")["airport"]
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return None
        raise


def _gateway_airports() -> list[dict]:
    p = config.get("cache_dir") / "gateway_airports.json"
    if not p.exists() or time.time() - p.stat().st_mtime > 7 * 86400:
        r = requests.get(f"{config.GATEWAY_API}/airports", headers={"User-Agent": config.USER_AGENT}, timeout=300)
        r.raise_for_status()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(r.content)
    return json.loads(p.read_text(encoding="utf-8"))["airports"]


def listed(ident: str) -> dict | None:
    """The airport's row in the Gateway airport list (also for airports awaiting scenery)."""
    return next((a for a in _gateway_airports() if a.get("AirportCode") == ident), None)


def gateway_neighbours(lat: float, lon: float, ident: str, radius_m: float = 3000) -> list[tuple[float, dict]]:
    """Gateway airports with another ID close to the point: the airport may already exist."""
    out = []
    for a in _gateway_airports():
        if a.get("AirportCode") == ident or a.get("Latitude") is None or a.get("Deprecated"):
            continue
        d = aptdat.dist_m((lat, lon), (a["Latitude"], a["Longitude"]))
        if d <= radius_m:
            out.append((d, a))
    return sorted(out, key=lambda x: x[0])


def nearest_gateway_meta(lat: float, lon: float, ident: str, k: int = 25) -> dict:
    """Country/region/transition metadata voted from the nearest Gateway airports.

    Only 'ISO3 Name' country values count (the Gateway format; older entries vary)."""
    rows = []
    for a in _gateway_airports():
        m = a.get("metadata") or {}
        if a.get("AirportCode") == ident or a.get("Latitude") is None or not m.get("country"):
            continue
        rows.append((aptdat.dist_m((lat, lon), (a["Latitude"], a["Longitude"])), m))
    rows.sort(key=lambda x: x[0])
    near = rows[:k]
    if not near:
        return {}

    def vote(key, pattern=None):
        c: dict[str, int] = {}
        for _, m in near:
            v = (m.get(key) or "").strip()
            if v and (pattern is None or re.match(pattern, v)):
                c[v] = c.get(v, 0) + 1
        return max(c, key=c.get) if c else ""

    # Transition altitude and level are voted as one pair and kept only if WED accepts it
    # (altitude 0-3000 ft below the level): separate votes gave 10010/10000 on XUK0068,
    # which WED validation rejects.
    pairs: dict[tuple[str, str], int] = {}
    for _, m in near:
        ta, tl = (m.get("transition_alt") or "").strip(), (m.get("transition_level") or "").strip()
        if ta and tl:
            pairs[(ta, tl)] = pairs.get((ta, tl), 0) + 1
    ta, tl = max(pairs, key=pairs.get) if pairs else ("", "")
    try:
        if not 0 <= float(tl) - float(ta) <= 3000:
            ta = tl = ""
    except ValueError:
        ta = tl = ""
    return {"country": vote("country", r"^[A-Z]{3} \S"), "region_code": vote("region_code"),
            "transition_alt": ta, "transition_level": tl,
            "_from": f"{len(near)} nearest Gateway airports (within {near[-1][0] / 1000:.0f} km)"}


# --- apt.dat building ---------------------------------------------------------------

def _surface(text: str) -> str:
    t = (text or "").lower()
    for pat, code in SURFACE:
        if re.search(pat, t):
            return code
    return "1"


def _recip(name: str) -> str:
    m = re.match(r"^(\d{1,2})([LRCWST]?)$", name)
    if not m:
        return ""
    n = (int(m.group(1)) + 18 - 1) % 36 + 1
    side = {"L": "R", "R": "L"}.get(m.group(2), m.group(2))
    return f"{n:02d}{side}"


def _pair_cifp(cifp: dict) -> list[tuple[str, str]]:
    pairs, used = [], set()
    for a in sorted(cifp):
        if a in used:
            continue
        b = _recip(a)
        if b in cifp and b not in used:
            pairs.append((a, b) if a < b else (b, a))
            used |= {a, b}
    return pairs


def _norm_rwy(n: str) -> str:
    m = re.match(r"^0?(\d{1,2})([LRCWST]?)$", (n or "").strip().upper())
    return f"{int(m.group(1)):02d}{m.group(2)}" if m else (n or "").strip().upper()


def build_runways(cifp: dict, oa: dict | None) -> tuple[list[dict], list[str]]:
    notes = []
    oa_rw = {}
    for r in (oa or {}).get("runways", []):
        oa_rw[(_norm_rwy(r["le_ident"]), _norm_rwy(r["he_ident"]))] = r
        oa_rw[(_norm_rwy(r["he_ident"]), _norm_rwy(r["le_ident"]))] = r
    out = []
    pairs = _pair_cifp(cifp)
    if pairs:
        for a, b in pairs:
            r = oa_rw.get((a, b), {})
            out.append({"ends": [(a, cifp[a]["pos"], cifp[a]["displaced_ft"]),
                                 (b, cifp[b]["pos"], cifp[b]["displaced_ft"])], "oa": r})
        notes.append(f"runway ends from X-Plane CIFP: {', '.join(a + '/' + b for a, b in pairs)}")
    elif oa:
        for r in oa.get("runways", []):
            try:
                le = (float(r["le_latitude_deg"]), float(r["le_longitude_deg"]))
                he = (float(r["he_latitude_deg"]), float(r["he_longitude_deg"]))
            except (TypeError, ValueError):
                notes.append(f"runway {r['le_ident']}/{r['he_ident']}: no coordinates in OurAirports - "
                             "draw it from imagery")
                continue
            out.append({"ends": [(_norm_rwy(r["le_ident"]), le, int(float(r["le_displaced_threshold_ft"] or 0))),
                                 (_norm_rwy(r["he_ident"]), he, int(float(r["he_displaced_threshold_ft"] or 0)))],
                        "oa": r})
        if out:
            notes.append("runway ends from OurAirports (no CIFP) - verify thresholds on imagery")
    if not out:
        notes.append("no runway data found - draw runways from imagery")
    rows = []
    for rw in out:
        r = rw["oa"]
        width_m = float(r["width_ft"]) * 0.3048 if r.get("width_ft") else 30.0
        if not r.get("width_ft"):
            notes.append(f"runway {rw['ends'][0][0]}/{rw['ends'][1][0]}: width unknown, set 30 m - "
                         "measure on imagery")
        surf = _surface(r.get("surface", "asphalt"))
        paved = surf in ("1", "2")
        lit = r.get("lighted") == "1"
        mark = "2" if paved else "0"   # non-precision markings for paved runways; adjust if ILS
        ends = []
        for name, (la, lo), disp_ft in rw["ends"]:
            ends.append(f"{name} {la:.8f} {lo:.8f} {disp_ft * 0.3048:.2f} 0.00 {mark} 0 0 0")
        rows.append({"line": f"100 {width_m:.2f} {surf} 0 0.25 0 {2 if lit else 0} {1 if paved else 0} "
                             + " ".join(ends), "ends": rw["ends"], "width": width_m})
    return rows, notes


def build_freqs(oa: dict | None) -> list[str]:
    out = []
    for f in (oa or {}).get("frequencies", []):
        try:
            khz = int(round(float(f["frequency_mhz"]) * 1000))
        except (TypeError, ValueError):
            continue
        if not 118000 <= khz <= 136990:
            continue
        typ = f"{f.get('type', '')} {f.get('description', '')}".lower()
        code = next((c for p, c in FREQ_CODE if re.search(p, typ)), "1051")
        label = re.sub(r"[^A-Za-z0-9 /-]", "", f.get("description") or f.get("type") or "")[:30].strip() or "UNICOM"
        out.append(f"{code} {khz} {label}")
    return sorted(set(out))


def seed_boundary(points: list[tuple[float, float]], center: tuple[float, float]) -> list[str]:
    pts = points or [center]
    s, w, n, e = aptdat.bbox(pts, SEED_MARGIN_M)
    ring = [(s, w), (n, w), (n, e), (s, e)]
    rows = ["130 Airport Boundary"]
    rows += [f"111 {la:.8f} {lo:.8f}" for la, lo in ring[:-1]]
    rows.append(f"113 {ring[-1][0]:.8f} {ring[-1][1]:.8f}")
    return rows


def _dsf_seed() -> str:
    return "\n".join(["A", "800", "DSF2TEXT", "",
                      "PROPERTY sim/west -180", "PROPERTY sim/east 180", "PROPERTY sim/north 90",
                      "PROPERTY sim/south -90", "PROPERTY sim/planet earth",
                      "PROPERTY sim/creation_agent gwup", "PROPERTY laminar/internal_revision 0",
                      "PROPERTY sim/overlay 1", ""])


def create(ident: str, lat: float | None = None, lon: float | None = None, name: str | None = None,
           city: str | None = None, elev_ft: float | None = None, use_ourairports: bool = True,
           force: bool = False) -> dict:
    ident = ident.upper()
    base = config.airport_dir(ident)
    if (base / "work").exists() and not force:
        raise FileExistsError(f"{base} already exists (use --force to re-seed)")
    row = listed(ident)
    gw = gateway_listing(ident) if row else None
    if row and not gw:   # listed, but the detail endpoint does not serve it: use the list row
        gw = {"icao": ident, "airportName": row.get("AirportName"), "latitude": row.get("Latitude"),
              "longitude": row.get("Longitude"), "recommendedSceneryId": row.get("RecommendedSceneryId"),
              "checkedOutBy": row.get("checkedOutBy"), "checkOutEndDate": row.get("checkOutEndDate"),
              "status": row.get("Status"), "scenery": []}
    if gw and gw.get("recommendedSceneryId"):
        raise RuntimeError(f"{ident} already has scenery #{gw['recommendedSceneryId']} on the Gateway - "
                           f"use 'gwup fetch {ident}' to update it")
    if gw and gw.get("checkedOutBy"):
        print(f"WARNING: {ident} is checked out by {gw['checkedOutBy']} until {gw.get('checkOutEndDate')}")
    oa = ourairports(ident) if use_ourairports else None
    cifp = cifp_runways(ident)
    report = []

    # reference point
    src = None
    if lat is not None and lon is not None:
        src = "user"
    elif gw and gw.get("latitude") is not None:
        lat, lon, src = float(gw["latitude"]), float(gw["longitude"]), "Gateway"
    elif oa:
        lat, lon, src = float(oa["latitude_deg"]), float(oa["longitude_deg"]), "OurAirports"
    elif cifp:
        p = [v["pos"] for v in cifp.values()]
        lat, lon, src = sum(x[0] for x in p) / len(p), sum(x[1] for x in p) / len(p), "CIFP"
    else:
        raise RuntimeError(f"no data for {ident}: give --lat and --lon (and --name)")
    report.append(f"reference point {lat:.6f},{lon:.6f} from {src}")
    if oa and src == "user":
        d = aptdat.dist_m((lat, lon), (float(oa["latitude_deg"]), float(oa["longitude_deg"])))
        if d > 5000:
            report.append(f"WARNING: OurAirports {oa['ident']} is {d / 1000:.1f} km from the given point - "
                          "check the ID")

    dup = gateway_neighbours(lat, lon, ident)
    for d, a in dup[:5]:
        has = "with scenery" if a.get("RecommendedSceneryId") else "awaiting scenery"
        report.append(f"WARNING: Gateway airport {a['AirportCode']} '{a.get('AirportName')}' ({has}) is "
                      f"{d / 1000:.1f} km away - if it is the same airport, update/claim that ID instead "
                      "of creating a duplicate (ask the user)")

    rws, notes = build_runways(cifp, oa)
    report += notes
    name = name or (oa or {}).get("name") or (gw or {}).get("airportName") or ident
    name = re.sub(r"\s+", " ", name.replace("Airport", "").replace("International", "Intl")).strip()[:40] or ident
    if elev_ft is None:
        cand = [v["elev_ft"] for v in cifp.values() if v.get("elev_ft") is not None]
        elev_ft = max(cand) if cand else float((oa or {}).get("elevation_ft") or 0)
    meta = nearest_gateway_meta(lat, lon, ident)
    if meta.get("_from"):
        report.append(f"country/region/transition metadata voted from the {meta.pop('_from')} - verify")
    md = {
        "city": city or (oa or {}).get("municipality", ""),
        "country": meta.get("country", ""),
        "datum_lat": f"{lat:.9f}", "datum_lon": f"{lon:.9f}",
        "gui_label": "2D",
        "iata_code": (oa or {}).get("iata_code", ""),
        "icao_code": ident if re.match(r"^[A-Z]{4}$", ident) and ((oa or {}).get("icao_code", "").upper() == ident
                                                                    or bool(cifp)) else "",
        "local_code": (oa or {}).get("local_code", "") if (oa or {}).get("local_code", "").upper() != ident else "",
        "region_code": meta.get("region_code") or (ident[:2] if re.match(r"^[A-Z]{4}$", ident) else ""),
        "transition_alt": meta.get("transition_alt") or "",
        "transition_level": meta.get("transition_level") or "",
    }
    header = ["I", "1200 Generated by gwup", "", f"1 {int(round(elev_ft))} 0 0 {ident} {name}"]
    meta_rows = [f"1302 {k} {v}" for k, v in md.items() if v]
    rw_pts = [p for r in rws for _, p, _ in r["ends"]]
    body = [r["line"] for r in rws] + seed_boundary(rw_pts, (lat, lon)) + build_freqs(oa)
    (base / "original").mkdir(parents=True, exist_ok=True)
    (base / "work").mkdir(parents=True, exist_ok=True)
    (base / "original" / f"{ident}.dat").write_text("\n".join(header + meta_rows + ["", "99", ""]), encoding="utf-8")
    (base / "original" / f"{ident}.txt").write_text(_dsf_seed(), encoding="utf-8")
    work_dat = "\n".join(header + meta_rows + body + ["", "99", ""])
    (base / "work" / f"{ident}.dat").write_text(work_dat, encoding="utf-8")
    (base / "work" / f"{ident}.txt").write_text(_dsf_seed(), encoding="utf-8")
    bnd = "\n".join(seed_boundary(rw_pts, (lat, lon)))
    gw_meta = {
        "icao": ident,
        "new_airport": True,
        "parent_scenery_id": None,
        "recommended_scenery_id": None,
        "seed_boundary": bnd,
        "airport": {"icao": ident, "airportName": name, "latitude": lat, "longitude": lon,
                    "elevation": elev_ft, "recommendedSceneryId": None,
                    **({k: v for k, v in gw.items() if k != "scenery"} if gw else {})},
        "scenery": {"type": "2D", "userName": None, "dateUploaded": None, "features": ""},
        "history": gateway.history(gw) if gw else [],
        "sources": {"gateway_listed": bool(gw), "cifp": bool(cifp), "ourairports": (oa or {}).get("ident")},
        "seed_report": report,
    }
    (base / "gateway.json").write_text(json.dumps(gw_meta, indent=2, ensure_ascii=False), encoding="utf-8")
    if not gw:
        report.append(f"{ident} is not listed on the Gateway: a new airport ID must be an official code "
                      "(ICAO, or the national/FAA code); moderators decline invented IDs")
    return {"dir": str(base), "report": report, "runways": len(rws)}
