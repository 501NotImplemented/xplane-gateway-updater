"""gwup - update a Scenery Gateway airport from satellite imagery (Laminar assets only).

Pipeline (see SKILL.md):  fetch -> imagery/overlay -> edit work/ -> check -> changelog
-> wed-import (WED GUI: import, Mow Grass, save, validate) -> wed-sync / wed-validate -> review
-> [user approves] approve -> upload-prep (WED GUI: upload, only with user's permission)
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import aptdat, changelog, check, config, dsftxt, gateway, imagery, library, rules, state, wed, wedsync


def _icao(s: str) -> str:
    return s.strip().upper()


def cmd_fetch(a):
    base = gateway.fetch(a.icao, a.scenery, a.force)
    meta = gateway.load_meta(a.icao)
    print(f"downloaded scenery #{meta['parent_scenery_id']} ({meta['scenery'].get('type')}, "
          f"{meta['scenery'].get('userName')}, {(meta['scenery'].get('dateUploaded') or '')[:10]}) -> {base}")
    declined = [h for h in meta["history"] if h["Status"] == "Declined" and h.get("moderatorComments")
                and "newer version" not in h["moderatorComments"]
                and "Test submission" not in h["moderatorComments"]]
    if declined:
        print("Past moderator rejections (avoid these):")
        for h in declined[:8]:
            print(f"  #{h['sceneryId']} {h['dateUploaded'][:10]} {h['userName']}: {h['moderatorComments']}")
    st = state.mark(a.icao, "fetched", scenery_id=meta["parent_scenery_id"])
    del st


def cmd_new(a):
    from . import newapt
    res = newapt.create(a.icao, a.lat, a.lon, a.name, a.city, a.elev_ft, not a.no_ourairports, a.force)
    print(f"seeded new airport {a.icao} -> {res['dir']} ({res['runways']} runway(s))")
    for line in res["report"]:
        print("  -", line)
    state.mark(a.icao, "fetched", scenery_id=None, new_airport=True)
    print("Next: gwup imagery", a.icao, "--set overview; trace boundary, pavements, ATC network, objects.")


def cmd_info(a):
    folder = config.airport_dir(a.icao) / a.source
    apt = aptdat.load(folder / f"{a.icao}.dat")
    dsf = dsftxt.load(folder / f"{a.icao}.txt")
    print(f"{apt.icao} {apt.name}  elev {apt.elevation_ft} ft")
    print("meta:", json.dumps(apt.meta, ensure_ascii=False))
    for r in apt.runways:
        e = r["ends"]
        print(f"runway {e[0]['name']}/{e[1]['name']} {r['surface']} {r['width']:.0f} m x "
              f"{aptdat.dist_m(e[0]['pos'], e[1]['pos']):.0f} m")
    print(f"helipads {len(apt.helipads)}, pavements {len(apt.pavements)} "
          f"({sum(p.area_m2() for p in apt.pavements):,.0f} m²), lines {len(apt.lines)}, "
          f"boundaries {len(apt.boundaries)}, signs {len(apt.signs)}, startups {len(apt.startups)}, "
          f"taxi {len(apt.taxi_nodes)}n/{len(apt.taxi_edges)}e, freqs {len(apt.freqs)}")
    kinds = {}
    for p in dsf.polygons:
        kinds[p.kind] = kinds.get(p.kind, 0) + 1
    print(f"DSF: objects {len(dsf.objects)}, polygons {kinds}, exclusions {len(dsf.exclusions())}")
    for i, p in enumerate(apt.pavements):
        if a.verbose:
            print(f"  pav[{i}] line {p.line_no} '{p.name}' {p.surface} {p.area_m2():,.0f} m²")


def cmd_imagery(a):
    bb = tuple(float(x) for x in a.bbox.split(",")) if a.bbox else imagery.airport_bbox(a.icao, a.margin)
    zoom = a.zoom or imagery.auto_zoom(bb, a.max_px)
    idx = imagery.make_set(a.icao, a.set, bb, zoom, a.sheet_px)
    print(f"set '{a.set}': zoom {zoom}, {len(idx['sheets'])} sheet(s), "
          f"~{idx['sheets'][0]['m_per_px']} m/px -> {imagery.set_dir(a.icao, a.set)}")
    for src in a.overlay:
        for p in imagery.overlay_set(a.icao, a.set, src, not a.no_labels):
            print("  ", p)


def cmd_overlay(a):
    for p in imagery.overlay_set(a.icao, a.set, a.source, not a.no_labels):
        print(p)


def _parse_pts(s: str) -> list[tuple[float, float]]:
    return [tuple(float(v) for v in p.split(",")) for p in s.replace(";", " ").split()]


def cmd_px2ll(a):
    pts = [imagery.px2ll(a.icao, a.set, a.sheet, x, y) for x, y in _parse_pts(a.points)]
    n = len(pts)
    for i, (la, lo) in enumerate(pts):
        if a.fmt == "apt":
            code = "111"
            if i == n - 1:
                code = "113" if a.closed else "115"
            print(f"{code} {la:.8f} {lo:.8f}" + (f" {a.line_attr}" if a.line_attr else ""))
        elif a.fmt == "dsf":
            print(f"POLYGON_POINT {lo:.9f} {la:.9f}")
        else:
            print(f"{la:.8f} {lo:.8f}")


def cmd_ll2px(a):
    for la, lo in _parse_pts(a.points):
        x, y = imagery.ll2px(a.icao, a.set, a.sheet, la, lo)
        print(f"{x:.1f},{y:.1f}")


def cmd_place(a):
    from . import place
    res = place.apply(a.icao, a.set, a.sheet, a.asset, place.parse_spec(a.points),
                      [int(x.lstrip("o")) for x in a.reuse.split(",")] if a.reuse else None,
                      [int(x.lstrip("o")) for x in a.remove.split(",")] if a.remove else None,
                      center=a.center)
    print(res)


def cmd_lib(a):
    if a.check:
        print(json.dumps(library.classify(set(a.check)), indent=1))
    else:
        for p in library.search(a.term, a.limit):
            print(p)


def cmd_check(a):
    res = check.run(a.icao, a.source)
    print(check.format_report(res))
    if a.source == "work":
        state.mark(a.icao, "checked", work_hash=state.work_hash(a.icao),
                   errors=len(res["errors"]), warnings=len(res["warnings"]))
    sys.exit(1 if res["errors"] else 0)


def _wed_status(icao: str) -> str:
    st = state.load(icao)
    v = st.get("wed_validated")
    if v and v.get("content_hash") == state.content_hash(icao):
        return f"passed ({v['warnings']} warning(s)) on {v['at']}"
    return "not yet passed for the current files"


def cmd_changelog(a):
    cl, ac = changelog.write(a.icao, _wed_status(a.icao))
    print(cl.read_text(encoding="utf-8"))
    print("---- artist comments ----")
    print(ac.read_text(encoding="utf-8"))


def cmd_wed_import(a):
    saved = wed.import_session(a.icao)
    if not saved:
        sys.exit("WED closed WITHOUT File > Save: earth.wed.xml was not written, the import is lost.\n"
                 "Import leftovers were removed from the package; run wed-import again and press "
                 "File > Save (Ctrl+S) before Validate.")
    state.mark(a.icao, "wed_imported", work_hash=state.work_hash(a.icao))
    if wed.validation_report(a.icao)["exists"]:
        print(f"next: gwup wed-sync {a.icao}  (carries Mow Grass into work/ and records the validation)")


def cmd_wed_sync(a):
    """Mow Grass etc. from the validated earth.wed.xml into work/ without another WED round."""
    icao = a.icao
    if wed.is_running() and not wed.open_for_upload(icao):
        sys.exit("close WED first")    # an import session: scenery_id is patched only after it closes
    xml = wed.wed_xml(icao)
    if not xml.exists():
        sys.exit("no earth.wed.xml - import and File > Save in WED first")
    rep = wed.validation_report(icao)
    ok, why = wed.report_is_current(icao)
    if not ok:
        sys.exit(f"{why}: validate in WED after the last save first (File > Validate, then close "
                 "without saving)")
    if rep["errors"]:
        sys.exit(f"WED validation has {len(rep['errors'])} error(s) - fix work/ and re-import:\n  "
                 + "\n  ".join(rep["errors"]))
    if state.load(icao).get("wed_imported", {}).get("work_hash") != state.work_hash(icao):
        sys.exit("work/ changed after the last wed-import - the WED project is not the work copy; re-import")
    txt = config.airport_dir(icao) / "work" / f"{icao}.txt"
    try:
        bak = xml.with_name(xml.name + ".gwup.bak")       # the project as it was right after the import
        n_obj, n_pol, n_mov = wedsync.wed_sync(xml, txt, bak if bak.exists() else None)
    except ValueError as e:
        sys.exit(f"wed-sync refused: {e}")
    print(f"carried from WED into work/: {n_obj} terrain_FX object(s), {n_pol} polygon(s), "
          f"{n_mov} moved node(s)")
    state.mark(icao, "wed_imported", work_hash=state.work_hash(icao), synced_from_wed=True)
    cmd_wed_validate(a)


def cmd_patch(a):
    print(wed.patch_scenery_id(a.icao))


def cmd_wed_open(a):
    if wed.is_running():
        sys.exit("WED is already running")
    wed.ensure_package(a.icao)
    p = wed.launch(a.icao)
    print(f"WED started (pid {p.pid}) with package {config.package_name(a.icao)}", flush=True)
    if a.no_wait:
        return
    wed.watch_validation(a.icao, p)  # snapshot at Validate time (see wed.report_is_current)
    print("WED closed.", flush=True)


def cmd_wed_validate(a):
    rep = wed.validation_report(a.icao)
    xml = wed.wed_xml(a.icao)
    if not xml.exists():
        sys.exit("no earth.wed.xml - run wed-import first")
    if not rep["exists"]:
        sys.exit("no validation_report.txt - run File > Validate in WED (export target: Airport Scenery Gateway)")
    ok, why = wed.report_is_current(a.icao)
    if not ok:
        sys.exit(f"{why} - validate again after the last save")
    if why != "validated after the last save":
        print(f"note: {why}")
    st = state.load(a.icao)
    imp = st.get("wed_imported", {})
    if imp.get("work_hash") != state.work_hash(a.icao):
        sys.exit("work/ files changed after the last wed-import - re-import before validating")
    print(f"WED report {rep['mtime']}: {len(rep['errors'])} error(s), {len(rep['warnings'])} warning(s)")
    for e in rep["errors"]:
        print("  ERROR  ", e)
    for w in rep["warnings"]:
        print("  WARNING", w)
    if rep["errors"]:
        state.mark(a.icao, "wed_failed", errors=rep["errors"])
        sys.exit(1)
    state.mark(a.icao, "wed_validated", content_hash=state.content_hash(a.icao),
               warnings=len(rep["warnings"]), warning_lines=rep["warnings"])
    print("WED validation PASSED for the current files.")


def cmd_review(a):
    icao = a.icao
    base = config.airport_dir(icao)
    res = check.run(icao)
    cl, ac = changelog.write(icao, _wed_status(icao))
    st = state.load(icao)
    sets = sorted(p.name for p in (base / "imagery").glob("*") if p.is_dir()) if (base / "imagery").exists() else []
    lines = [f"# Review: {icao}", "", f"Content hash: `{state.content_hash(icao)}`", "",
             f"- Pre-check: {len(res['errors'])} error(s), {len(res['warnings'])} warning(s)",
             f"- WED validation: {_wed_status(icao)}",
             f"- Approved: {'yes (' + st['approved']['at'] + ')' if st.get('approved', {}).get('content_hash') == state.content_hash(icao) else 'no'}",
             "", "## Before / after", ""]
    for s in sets:
        idx = imagery.load_index(icao, s)
        for sh in idx["sheets"]:
            for src in ("original", "work"):
                p = imagery.set_dir(icao, s) / f"{sh['id']}_{src}.png"
                if p.exists():
                    lines.append(f"![{s} {sh['id']} {src}](imagery/{s}/{p.name})")
            lines.append("")
    if res["warnings"]:
        lines += ["## Pre-check warnings", ""] + [f"- {w}" for w in res["warnings"]] + [""]
    lines += ["## Moderator checklist (manual)", ""]
    lines += [f"- [ ] {r.title} — {r.fix}" for r in rules.manual()] + [""]
    lines += ["## Changelog", "", cl.read_text(encoding="utf-8"), "",
              "## Artist comments (for the upload dialog)", "", "```",
              ac.read_text(encoding="utf-8").strip(), "```"]
    out = base / "REVIEW.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(out)


def cmd_approve(a):
    icao = a.icao
    v = state.load(icao).get("wed_validated")
    h = state.content_hash(icao)
    if not v or v.get("content_hash") != h:
        sys.exit("refused: WED validation has not passed for the current files")
    errors = check.run(icao)["errors"]
    inherited = []
    if errors and (config.airport_dir(icao) / "original").exists():
        # errors already present, word for word, in the Gateway version this update is based on
        # were accepted by the moderators there; they do not block approval but are reported
        orig = set(check.run(icao, "original")["errors"])
        inherited = [e for e in errors if e in orig]
        errors = [e for e in errors if e not in orig]
    if errors:
        sys.exit("refused: pre-check has errors:\n  " + "\n  ".join(errors))
    for e in inherited:
        print(f"inherited from the previous Gateway version (not blocking): {e}")
    state.mark(icao, "approved", content_hash=h, by=a.by, inherited_errors=inherited)
    print(f"approved content {h}")


def cmd_upload_prep(a):
    icao = a.icao
    st = state.load(icao)
    h = state.content_hash(icao)
    if st.get("approved", {}).get("content_hash") != h:
        sys.exit("refused: current files are not the approved ones (run review/approve again)")
    if st.get("wed_validated", {}).get("content_hash") != h:
        sys.exit("refused: WED validation is not current")
    same, now = gateway.is_still_recommended(icao)
    if not same:
        sys.exit(f"refused: Gateway recommended version changed to #{now} since download - merge first")
    apt = gateway.airport_or_none(icao) or {}   # None: new airport, still 'Awaiting Scenery'
    if apt.get("checkedOutBy"):
        print(f"WARNING: checked out by {apt['checkedOutBy']} until {apt.get('checkOutEndDate')}")
    lines = (config.airport_dir(icao) / "artist_comments.txt").read_text(encoding="utf-8").splitlines()
    # WED's upload comment field is single-line: multi-line clipboard text does not paste
    ac = " ".join(l.strip() + ("" if l.strip()[-1:] in ".!?" else ".") for l in lines if l.strip())
    if not a.no_launch:
        if wed.is_running():
            cmds = wed.running_cmdlines()
            if any("gateway_api_url" in c for c in cmds):
                sys.exit("refused: the running WED talks to gwup's local gateway "
                         "(--gateway_api_url); close it and run upload-prep again")
            pkg = f"--package={config.package_name(icao)}"
            if cmds and not any(pkg in c for c in cmds):
                print(f"WARNING: the running WED was not opened with {pkg}: "
                      "make sure the upload goes from that package")
            elif not cmds:
                print("WED is running - could not read its command line; make sure it was NOT "
                      "started with the local gateway URL.")
            else:
                print(f"WED is already running on {pkg} against the real Gateway - upload from it.")
        else:
            wed.launch(icao)
            print("WED started against the real Gateway.")
            # copied before the launch, the comment was gone when the user pasted it (UKKK, 2026-12-09)
            time.sleep(5)
    wed.copy_to_clipboard(ac)
    print("Artist comments copied to clipboard (Ctrl+V into WED's comment field):\n" + ac)
    print("In WED: select the airport, File > Upload to Gateway (target 'Airport Scenery Gateway'),"
          " paste comments, log in, Upload. Then run: gwup uploaded", icao, "<sceneryId>")


def cmd_uploaded(a):
    state.mark(a.icao, "uploaded", scenery_id=a.scenery_id, content_hash=state.content_hash(a.icao))
    print("recorded")
    # Keep Custom Scenery/GWUP_<ICAO>_<Name> until the airport ships in a released X-Plane version:
    # until then the sim has the airport only through this pack. --drop-link removes it afterwards
    # (the package stays in airports/<ICAO>/package; wed-import / wed-open recreate the junction).
    if not a.drop_link:
        print("kept the WED package link: drop it only once the airport is in a released X-Plane version"
              f" (gwup uploaded {a.icao} {a.scenery_id} --drop-link)")
        return
    link = wed.link_path(a.icao)
    if link.exists():
        if wed.is_running():
            print(f"WED is running: close it, then remove the junction {link} (rmdir, junction only)")
        else:
            wed.remove_link(a.icao)
            print(f"removed junction {link} (package kept in {wed.package_dir(a.icao)})")


def cmd_rules(a):
    from .rules import mine
    if a.checks:
        print(rules.describe_checks())
    elif a.lint:
        problems = rules.lint()
        print("\n".join(problems) or f"{len(rules.load())} rule(s), no problems")
        sys.exit(1 if problems else 0)
    elif a.collect:
        print("comments ->", mine.collect(min_submissions=a.min_submissions, limit=a.limit))
    elif a.mine is not None:
        from pathlib import Path
        path = Path(a.mine) if a.mine else mine.default_dir() / "comments.jsonl"
        print(mine.mine(rules.load(), path, a.since))
    else:
        print(rules.describe())


def cmd_config(a):
    if a.init:
        print("template:", config.init_file())
    print("config file:", config.config_file() or "(none)")
    for k, v, src in config.describe():
        print(f"  {k:13} {v}  [{src or '-'}]")


def _floats(s: str, n: int, what: str) -> tuple[float, ...]:
    v = tuple(float(x) for x in s.replace(" ", "").split(","))
    if len(v) != n:
        sys.exit(f"{what}: {n} comma-separated numbers")
    return v


def cmd_boundaries(a):
    from . import boundaries
    if not (a.bbox or a.point):
        sys.exit("give --bbox s,w,n,e and/or --point lat,lon")
    pt = _floats(a.point, 2, "--point") if a.point else None
    bb = _floats(a.bbox, 4, "--bbox") if a.bbox else (pt[0], pt[1], pt[0], pt[1])
    rows = boundaries.query(bb, a.margin_km * 1000, point=pt)
    if a.json:
        out = json.dumps(rows, ensure_ascii=False, indent=1)
        if a.json == "-":
            print(out)
        else:
            open(a.json, "w", encoding="utf-8").write(out)
            print(f"{len(rows)} airport(s) -> {a.json}")
        return
    for r in rows:
        extra = ""
        if pt is not None:
            extra = "  INSIDE" if r["inside"] else (f"  {r['distance_m']:.0f} m away" if r["distance_m"] is not None else "")
        print(f"{r['id']:9} {str(r['scenery_id'] or '-'):>7} {len(r['rings'])} ring(s)  {r['status'] or ''}  "
              f"{r['name'] or ''}{extra}")
    if not rows:
        print("no Gateway airports there")


def cmd_export_pack(a):
    from pathlib import Path
    from . import pack
    for line in pack.export(a.icao, Path(a.dest), src=a.source, force=a.force, with_wed=a.wed,
                            dry_run=a.dry_run):
        print(line)


def cmd_status(a):
    st = state.load(a.icao)
    print(json.dumps(st, indent=1, ensure_ascii=False))
    print("current content hash:", state.content_hash(a.icao), " work hash:", state.work_hash(a.icao))


def main(argv=None):
    p = argparse.ArgumentParser(prog="gwup", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def sp(name, fn, help_):
        s = sub.add_parser(name, help=help_)
        s.set_defaults(fn=fn)
        if name not in ("lib", "config", "rules", "boundaries"):
            s.add_argument("icao", type=_icao, metavar="ID",
                           help="airport ID as on the Gateway: ICAO (UKLL) or, for airports without "
                                "one, the local/X-Plane ID (E46, XK008Q, AE-0003)")
        return s

    s = sp("config", cmd_config, "show resolved paths (env / gwup.toml / auto-detect)")
    s.add_argument("--init", action="store_true", help="write a gwup.toml template in the repo root")
    s = sp("rules", cmd_rules, "list moderator rules (rules/*.md), checks, lint, collect/mine moderator comments")
    s.add_argument("--checks", action="store_true", help="list the checks a rule file can use, with parameters")
    s.add_argument("--lint", action="store_true", help="validate the rule files")
    s.add_argument("--collect", action="store_true", help="collect moderator comments from Gateway airport pages")
    s.add_argument("--min-submissions", type=int, default=4, help="--collect: airports with at least N submissions")
    s.add_argument("--limit", type=int, help="--collect: read at most N airport pages")
    s.add_argument("--mine", nargs="?", const="", metavar="COMMENTS_JSONL",
                   help="report which moderator comments the rules cover (default: collected comments)")
    s.add_argument("--since", default="", help="--mine: only comments from this date on (YYYY-MM-DD)")
    s = sp("fetch", cmd_fetch, "download recommended Gateway scenery into airports/<ICAO>")
    s.add_argument("--scenery", type=int)
    s.add_argument("--force", action="store_true")
    s = sp("new", cmd_new, "seed a NEW airport (not on the Gateway yet) from CIFP/OurAirports/coordinates")
    s.add_argument("--lat", type=float)
    s.add_argument("--lon", type=float)
    s.add_argument("--name")
    s.add_argument("--city")
    s.add_argument("--elev-ft", type=float)
    s.add_argument("--no-ourairports", action="store_true", help="do not download OurAirports data")
    s.add_argument("--force", action="store_true")
    s = sp("info", cmd_info, "summary of original/ or work/")
    s.add_argument("--source", default="work", choices=["work", "original"])
    s.add_argument("-v", "--verbose", action="store_true")
    s = sp("imagery", cmd_imagery, "download satellite sheets (+ overlays)")
    s.add_argument("--set", default="overview")
    s.add_argument("--zoom", type=int)
    s.add_argument("--max-px", type=int, default=1400, help="auto zoom: whole bbox fits this size")
    s.add_argument("--sheet-px", type=int, default=1400)
    s.add_argument("--margin", type=float, default=150.0)
    s.add_argument("--bbox", help="south,west,north,east")
    s.add_argument("--overlay", nargs="*", default=["original"], choices=["original", "work"])
    s.add_argument("--no-labels", action="store_true")
    s = sp("overlay", cmd_overlay, "redraw layout on an imagery set")
    s.add_argument("--set", default="overview")
    s.add_argument("--source", default="work", choices=["work", "original"])
    s.add_argument("--no-labels", action="store_true")
    s = sp("px2ll", cmd_px2ll, "sheet pixels -> lat/lon (apt.dat 111/113, DSF POLYGON_POINT)")
    s.add_argument("--set", required=True)
    s.add_argument("--sheet", required=True)
    s.add_argument("--points", required=True, help='"x,y x,y ..."')
    s.add_argument("--fmt", default="ll", choices=["ll", "apt", "dsf"])
    s.add_argument("--closed", action="store_true")
    s.add_argument("--line-attr", default="", help="apt.dat line/light codes appended to nodes")
    s = sp("ll2px", cmd_ll2px, "lat/lon -> sheet pixels")
    s.add_argument("--set", required=True)
    s.add_argument("--sheet", required=True)
    s.add_argument("--points", required=True, help='"lat,lon lat,lon ..."')
    s = sp("place", cmd_place, "add/move DSF objects at sheet pixels (x,y,heading)")
    s.add_argument("--set", required=True)
    s.add_argument("--sheet", required=True)
    s.add_argument("--asset", required=True, help="Laminar library path")
    s.add_argument("--points", required=True, help='"x,y,hdg x,y,hdg ..."')
    s.add_argument("--reuse", help="existing objects of the same asset to move first, e.g. o151,o153")
    s.add_argument("--remove", help="objects to delete, e.g. o155")
    s.add_argument("--center", action="store_true",
                   help="points are the centre of the vehicle/aircraft on the imagery, not the model "
                        "origin (static aircraft: origin = nose gear)")
    s = sp("lib", cmd_lib, "search Laminar public library / check paths")
    s.add_argument("term", nargs="?", default="")
    s.add_argument("--limit", type=int, default=60)
    s.add_argument("--check", nargs="*")
    s = sp("check", cmd_check, "Gateway pre-validation (exit 1 on errors)")
    s.add_argument("--source", default="work", choices=["work", "original"])
    sp("changelog", cmd_changelog, "write CHANGELOG.md + artist_comments.txt")
    sp("wed-import", cmd_wed_import, "local gateway + WED; import & save in WED (blocks until WED exits)")
    sp("wed-sync", cmd_wed_sync, "after WED Import+Mow Grass+Save+Validate: carry Mow Grass into work/ "
                                  "and record the validation (no second WED round)")
    sp("patch-scenery-id", cmd_patch, "set airport scenery_id in earth.wed.xml to the Gateway parent")
    s = sp("wed-open", cmd_wed_open, "open the package in WED (real Gateway URL); waits for WED to exit "
                                     "and snapshots the project at each Validate")
    s.add_argument("--no-wait", action="store_true", help="return right after starting WED (no snapshot)")
    sp("wed-validate", cmd_wed_validate, "read WED validation_report.txt and record the result")
    sp("review", cmd_review, "write REVIEW.md (before/after, changelog, validation)")
    s = sp("approve", cmd_approve, "record the USER's approval of the current content")
    s.add_argument("--by", default="user")
    s = sp("upload-prep", cmd_upload_prep, "gate checks, comments to clipboard, open WED for upload")
    s.add_argument("--no-launch", action="store_true")
    s = sp("uploaded", cmd_uploaded, "record the new Gateway scenery id after upload")
    s.add_argument("scenery_id", type=int)
    s.add_argument("--drop-link", action="store_true",
                   help="also remove the Custom Scenery junction (only once the airport is in a released X-Plane version)")
    sp("status", cmd_status, "pipeline state")
    s = sp("boundaries", cmd_boundaries,
           "Gateway airports (recommended version boundaries) around an area or a point")
    s.add_argument("--bbox", help="south,west,north,east")
    s.add_argument("--point", help="lat,lon: also say whether it is inside a boundary")
    s.add_argument("--margin-km", type=float, default=5.0,
                   help="airports whose reference point is this far outside the area count too")
    s.add_argument("--json", metavar="FILE", help="write the rows as JSON ('-' = stdout)")
    s = sp("export-pack", cmd_export_pack,
           "build a standalone scenery pack (apt.dat + compiled DSF) from work/, original/ or a Gateway version")
    s.add_argument("dest", help="pack folder (Custom Scenery/<pack> or a repository copy)")
    s.add_argument("--from", dest="source", default="work",
                   help="work (default), original, uploaded, or a Gateway scenery id")
    s.add_argument("--force", action="store_true", help="replace apt.dat/DSF already there (backed up first)")
    s.add_argument("--wed", action="store_true", help="also copy package/earth.wed.xml")
    s.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
