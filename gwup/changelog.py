"""Semantic diff between the downloaded Gateway version and the updated work copy.

Produces CHANGELOG.md (full, for review) and artist_comments.txt (short, pasted into
WED's Gateway upload dialog). notes.md: its first line is the one-line upload comment
(a short feature list); the whole file is the summary on top of CHANGELOG.md.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from . import aptdat, config, dsftxt

MOVE_M = 2.0       # positions closer than this count as "unchanged"
MATCH_M = 25.0     # same-named things within this distance are "moved", further = removed+added


def _fmt_m2(a: float) -> str:
    return f"{a:,.0f} m²".replace(",", " ")


def _match_by_key(old, new, key, pos):
    """Pair items with equal key; returns (pairs, removed, added)."""
    pairs, used = [], set()
    removed = []
    for o in old:
        cand = [(aptdat.dist_m(pos(o), pos(n)), j) for j, n in enumerate(new)
                if j not in used and key(n) == key(o)]
        if cand:
            d, j = min(cand)
            if d <= MATCH_M:
                used.add(j)
                pairs.append((o, new[j], d))
                continue
        removed.append(o)
    added = [n for j, n in enumerate(new) if j not in used]
    return pairs, removed, added


def diff(icao: str) -> dict:
    base = config.airport_dir(icao)
    A0 = aptdat.load(base / "original" / f"{icao}.dat")
    A1 = aptdat.load(base / "work" / f"{icao}.dat")
    D0 = dsftxt.load(base / "original" / f"{icao}.txt")
    D1 = dsftxt.load(base / "work" / f"{icao}.txt")
    sec: dict[str, list[str]] = {}

    def add(section, line):
        sec.setdefault(section, []).append(line)

    # header/meta
    if (A0.name, A0.elevation_ft) != (A1.name, A1.elevation_ft):
        add("Airport", f"Header: '{A0.name}' {A0.elevation_ft} ft → '{A1.name}' {A1.elevation_ft} ft")
    for k in sorted(set(A0.meta) | set(A1.meta)):
        if A0.meta.get(k) != A1.meta.get(k):
            add("Metadata", f"{k}: {A0.meta.get(k, '—')!s} → {A1.meta.get(k, '—')!s}")
    f0 = {(f["mhz"], f["name"]) for f in A0.freqs}
    f1 = {(f["mhz"], f["name"]) for f in A1.freqs}
    for m, n in sorted(f1 - f0):
        add("Frequencies", f"added {n} {m}")
    for m, n in sorted(f0 - f1):
        add("Frequencies", f"removed {n} {m}")

    # runways
    rk = lambda r: "/".join(e["name"] for e in r["ends"])
    r0 = {rk(r): r for r in A0.runways}
    r1 = {rk(r): r for r in A1.runways}
    for k in r1.keys() - r0.keys():
        r = r1[k]
        add("Runways", f"added {k} ({r['surface']}, {r['width']:.0f} m wide, "
                       f"{aptdat.dist_m(r['ends'][0]['pos'], r['ends'][1]['pos']):.0f} m long)")
    for k in r0.keys() - r1.keys():
        add("Runways", f"removed {k}")
    for k in r0.keys() & r1.keys():
        a, b = r0[k], r1[k]
        ch = []
        if a["surface"] != b["surface"]:
            ch.append(f"surface {a['surface']} → {b['surface']}")
        if abs(a["width"] - b["width"]) > 0.3:
            ch.append(f"width {a['width']:.1f} → {b['width']:.1f} m")
        for ea, eb in zip(a["ends"], b["ends"]):
            d = aptdat.dist_m(ea["pos"], eb["pos"])
            if d > 1.0:
                ch.append(f"threshold {ea['name']} moved {d:.1f} m")
            if abs(ea["displaced"] - eb["displaced"]) > 0.5:
                ch.append(f"{ea['name']} displaced threshold {ea['displaced']:.0f} → {eb['displaced']:.0f} m")
        if ch:
            add("Runways", f"{k}: " + "; ".join(ch))

    # helipads
    hp, hr, ha = _match_by_key(A0.helipads, A1.helipads, lambda h: h["name"], lambda h: h["pos"])
    for h in ha:
        add("Helipads", f"added {h['name']}")
    for h in hr:
        add("Helipads", f"removed {h['name']}")
    for a, b, d in hp:
        if d > MOVE_M:
            add("Helipads", f"{a['name']} moved {d:.0f} m")

    # pavements: compare by total area per surface + named items
    def pav_stats(apt):
        c = Counter()
        for p in apt.pavements:
            c[p.surface or "?"] += p.area_m2()
        return c
    s0, s1 = pav_stats(A0), pav_stats(A1)
    for surf in sorted(set(s0) | set(s1)):
        d = s1[surf] - s0[surf]
        if abs(d) > 50:
            add("Pavement", f"{surf}: {_fmt_m2(s0[surf])} → {_fmt_m2(s1[surf])} ({'+' if d > 0 else ''}{_fmt_m2(d)})")
    pp, pr, pa = _match_by_key(A0.pavements, A1.pavements, lambda p: p.name, lambda p: p.centroid())
    for p in pa:
        add("Pavement", f"new area '{p.name or 'unnamed'}' ({p.surface}, {_fmt_m2(p.area_m2())})")
    for p in pr:
        add("Pavement", f"removed area '{p.name or 'unnamed'}' ({p.surface}, {_fmt_m2(p.area_m2())})")
    for a, b, _ in pp:
        da = b.area_m2() - a.area_m2()
        if abs(da) > max(30, 0.03 * a.area_m2()) or a.surface != b.surface:
            extra = f", surface {a.surface} → {b.surface}" if a.surface != b.surface else ""
            add("Pavement", f"reshaped '{a.name or 'unnamed'}' ({_fmt_m2(a.area_m2())} → {_fmt_m2(b.area_m2())}{extra})")

    # markings / lines
    l0 = sum(c.length_m() for c in A0.lines)
    l1 = sum(c.length_m() for c in A1.lines)
    if abs(l1 - l0) > 20 or len(A0.lines) != len(A1.lines):
        add("Markings & lights", f"linear features: {len(A0.lines)} → {len(A1.lines)} "
                                 f"({l0:,.0f} m → {l1:,.0f} m)".replace(",", " "))

    # boundary
    b0 = sum(c.area_m2() for c in A0.boundaries)
    b1 = sum(c.area_m2() for c in A1.boundaries)
    if abs(b1 - b0) > 100 or len(A0.boundaries) != len(A1.boundaries):
        add("Boundary", f"traced to imagery: {_fmt_m2(b0)} → {_fmt_m2(b1)}")

    # signs, windsocks, beacons, viewpoints
    for label, l0_, l1_, key in (
            ("Taxi signs", A0.signs, A1.signs, lambda s: s["text"]),
            ("Windsocks", A0.windsocks, A1.windsocks, lambda s: "windsock"),
            ("Beacons", A0.beacons, A1.beacons, lambda s: s["type"]),
            ("Tower viewpoint", A0.viewpoints, A1.viewpoints, lambda s: "viewpoint")):
        p, r, a = _match_by_key(l0_, l1_, key, lambda s: s["pos"])
        moved = [x for x in p if x[2] > MOVE_M]
        if a or r or moved:
            add(label if label != "Taxi signs" else "Markings & lights",
                f"{label.lower()}: +{len(a)} added, −{len(r)} removed, {len(moved)} moved")

    # ramp starts
    sp, sr, sa = _match_by_key(A0.startups, A1.startups, lambda s: s["name"], lambda s: s["pos"])
    if sa:
        add("Ramp starts", "added: " + ", ".join(s["name"] for s in sa))
    if sr:
        add("Ramp starts", "removed: " + ", ".join(s["name"] for s in sr))
    mv = [a["name"] for a, b, d in sp if d > MOVE_M or abs(a["heading"] - b["heading"]) > 3]
    if mv:
        add("Ramp starts", "repositioned: " + ", ".join(mv))
    ch = [f"{a['name']} ({a['type']}/{a['classes']} → {b['type']}/{b['classes']})"
          for a, b, _ in sp if (a["type"], a["classes"]) != (b["type"], b["classes"])]
    if ch:
        add("Ramp starts", "type changed: " + ", ".join(ch))

    # ATC
    if (len(A0.taxi_nodes), len(A0.taxi_edges)) != (len(A1.taxi_nodes), len(A1.taxi_edges)):
        add("ATC taxi routes", f"network: {len(A0.taxi_nodes)} nodes/{len(A0.taxi_edges)} edges → "
                               f"{len(A1.taxi_nodes)} nodes/{len(A1.taxi_edges)} edges")
    n0 = {e["name"] for e in A0.taxi_edges if e["name"] and e["type"] != "runway"}
    n1 = {e["name"] for e in A1.taxi_edges if e["name"] and e["type"] != "runway"}
    if n1 - n0:
        add("ATC taxi routes", "new taxiway names: " + ", ".join(sorted(n1 - n0)))
    if n0 - n1:
        add("ATC taxi routes", "removed taxiway names: " + ", ".join(sorted(n0 - n1)))
    if A0.flows != A1.flows:
        add("ATC taxi routes", f"ATC flows/rules changed ({len(A0.flows)} → {len(A1.flows)} rows)")
    if (len(A0.truck_parkings), len(A0.truck_dests)) != (len(A1.truck_parkings), len(A1.truck_dests)):
        add("Ground service", f"truck parkings {len(A0.truck_parkings)} → {len(A1.truck_parkings)}, "
                              f"destinations {len(A0.truck_dests)} → {len(A1.truck_dests)}")

    # 3D: objects and polygons from the DSF
    def short(a: str) -> str:
        return a.replace("lib/airport/", "").rsplit(".", 1)[0]
    op, orm, oad = _match_by_key(D0.objects, D1.objects, lambda o: o.asset, lambda o: o.pos)
    # Same asset removed in one place and added elsewhere = relocated, not removed + added.
    relocated = 0
    for o in list(orm):
        twin = next((n for n in oad if n.asset == o.asset), None)
        if twin is not None:
            orm.remove(o)
            oad.remove(twin)
            relocated += 1
    if relocated:
        add("Objects", f"relocated {relocated} (moved more than {MATCH_M:.0f} m)")
    for label, items in (("added", oad), ("removed", orm)):
        if items:
            c = Counter(short(o.asset) for o in items)
            add("Objects", f"{label} {len(items)}: " + ", ".join(f"{n}× {a}" if n > 1 else a
                                                                 for a, n in c.most_common(12))
                + (" …" if len(c) > 12 else ""))
    moved = [a for a, b, d in op if d > MOVE_M or abs(a.heading - b.heading) > 3]
    if moved:
        add("Objects", f"repositioned/rotated {len(moved)}")
    for kind, label in (("fac", "Buildings (facades)"), ("for", "Vegetation (forests)"),
                        ("lin", "Lines"), ("pol", "Ground polygons"), ("str", "Object strings")):
        g0 = [p for p in D0.polygons if p.kind == kind]
        g1 = [p for p in D1.polygons if p.kind == kind]
        cen = lambda p: p.rings[0][0] if p.rings and p.rings[0] else (0, 0)
        pp_, pr_, pa_ = _match_by_key(g0, g1, lambda p: p.asset, cen)
        chg = [a for a, b, d in pp_ if a.rings != b.rings or a.param != b.param]
        if pa_ or pr_ or chg:
            add(label, f"+{len(pa_)} added, −{len(pr_)} removed, {len(chg)} reshaped"
                + (": " + ", ".join(sorted({short(p.asset) for p in pa_})[:8]) if pa_ else ""))
    if D0.exclusions() != D1.exclusions():
        add("Exclusions", f"exclusion zones {len(D0.exclusions())} → {len(D1.exclusions())}")
    return sec


ORDER = ["Airport", "Metadata", "Frequencies", "Runways", "Helipads", "Boundary", "Pavement",
         "Markings & lights", "Ramp starts", "ATC taxi routes", "Ground service", "Objects",
         "Buildings (facades)", "Vegetation (forests)", "Ground polygons", "Lines", "Object strings",
         "Exclusions"]


def write(icao: str, wed_status: str = "not run") -> tuple[Path, Path]:
    icao = icao.upper()
    base = config.airport_dir(icao)
    sec = diff(icao)
    meta = (base / "gateway.json")
    import json
    m = json.loads(meta.read_text(encoding="utf-8"))
    notes_p = base / "notes.md"
    notes = notes_p.read_text(encoding="utf-8").strip() if notes_p.exists() else ""
    if re.search(r"[Ѐ-ӿ]", notes):
        raise ValueError(f"{notes_p} must be written in English (the changelog and artist comments are public)")
    if m.get("new_airport"):
        src = m.get("sources", {})
        used = [s for s, ok in (("X-Plane CIFP", src.get("cifp")), ("OurAirports", src.get("ourairports")))
                if ok]
        origin = [f"New airport (no previous Gateway scenery). Seed data: {', '.join(used) or 'manual'}.",
                  "Layout drawn from satellite imagery (ESRI World Imagery) using Laminar Research "
                  "library assets only."]
        title = "new Gateway airport"
    else:
        origin = [f"Based on Gateway scenery #{m['parent_scenery_id']} by {m['scenery'].get('userName')} "
                  f"({(m['scenery'].get('dateUploaded') or '')[:10]}, {m['scenery'].get('type')}).",
                  "Layout updated from satellite imagery (ESRI World Imagery) using Laminar Research "
                  "library assets only."]
        title = "Gateway update"
    lines = [f"# {icao} {m['airport'].get('airportName', '')} — {title}", ""] + origin + [
             f"WED validation (Gateway target): {wed_status}.", ""]
    if notes:
        lines += ["## Summary", "", notes, ""]
    lines += ["## Changes", ""]
    if not sec:
        lines.append("_No differences from the Gateway version._")
    for k in ORDER + [k for k in sec if k not in ORDER]:
        if k in sec:
            lines.append(f"### {k}")
            lines += [f"- {x}" for x in sec[k]]
            lines.append("")
    cl = base / "CHANGELOG.md"
    cl.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

    # Artist comments for the upload dialog: ONE short line listing the features - the first
    # line of notes.md. The full story stays in CHANGELOG.md / REVIEW.md, not in the upload field.
    first = next((l.lstrip("-*# ").strip() for l in notes.splitlines() if l.strip()), "")
    if not first:
        first = "; ".join(f"{k}: {sec[k][0]}" for k in ORDER if k in sec)
    acp = base / "artist_comments.txt"
    text = first + "\n"
    for u, s in (("→", "->"), ("×", "x"), ("−", "-"), ("…", "..."), ("—", "-"), ("–", "-")):
        text = text.replace(u, s)   # plain ASCII for the Gateway upload dialog
    acp.write_text(text, encoding="utf-8")
    return cl, acp
