"""Build a standalone scenery pack (Earth nav data/apt.dat + a compiled DSF) from a gwup layout.

Uses: update the author's own pack after approve, start a custom pack on top of the version
that went to the Gateway, rebuild a local pack from the uploaded version after the user edited
it in WED. The source is `work/`, `original/`, the version recorded by `gwup uploaded`, or any
Gateway scenery id.

The DSF text gwup keeps (and WED uploads) spans the whole planet (sim/west -180 ...); DSFTool
needs the 1x1 degree tile instead, so the bounds are rewritten. Files already in the pack are
never deleted: apt.dat and the DSF are replaced only with --force and backed up next to
themselves first (*.bak_gwup_<time>; X-Plane loads only apt.dat and *.dsf).
"""
from __future__ import annotations

import math
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import config, gateway, state

BOUND_RE = re.compile(r"^PROPERTY\s+sim/(west|east|north|south)\s+\S+\s*$", re.M)


def source_files(icao: str, src: str) -> tuple[Path, Path | None, str]:
    """(apt.dat, DSF text or None, description) for src = work | original | uploaded | <scenery id>."""
    base = config.airport_dir(icao)
    if src in ("work", "original"):
        dat, txt = base / src / f"{icao}.dat", base / src / f"{icao}.txt"
        if not dat.exists():
            raise SystemExit(f"{dat} not found")
        return dat, (txt if txt.exists() else None), f"{src}/"
    if src == "uploaded":
        sid = state.load(icao).get("uploaded", {}).get("scenery_id")
        if not sid:
            raise SystemExit(f"{icao}: no upload recorded (gwup uploaded {icao} <sceneryId>)")
    elif src.isdigit():
        sid = int(src)
    else:
        raise SystemExit(f"--from: work, original, uploaded or a Gateway scenery id, not {src!r}")
    files = gateway.scenery_files(sid)
    dat = files.get(f"{icao}.dat") or next((p for n, p in files.items() if n.lower().endswith(".dat")), None)
    if dat is None:
        raise SystemExit(f"Gateway scenery {sid} has no apt.dat")
    txt = files.get(f"{icao}.txt") or next((p for n, p in files.items() if n.lower().endswith(".txt")), None)
    return dat, txt, f"Gateway scenery {sid}"


def _coords(text: str):
    """(lon, lat) of every placed vertex and object in a DSF text."""
    for line in text.splitlines():
        t = line.split()
        if not t:
            continue
        if t[0] in ("POLYGON_POINT", "SEGMENT", "SEGMENT_CURVED") and len(t) >= 3:
            i = 1 if t[0] == "POLYGON_POINT" else 2
            yield float(t[i]), float(t[i + 1])
        elif t[0] == "OBJECT" and len(t) >= 4:
            yield float(t[2]), float(t[3])


def tiles(text: str) -> set[tuple[int, int]]:
    """(south, west) of every 1x1 degree tile the DSF text places something in."""
    return {(math.floor(lat), math.floor(lon)) for lon, lat in _coords(text)}


def tile_text(text: str, south: int, west: int) -> str:
    """The DSF text with its bounds set to one tile."""
    vals = {"west": west, "east": west + 1, "south": south, "north": south + 1}
    out, n = BOUND_RE.subn(lambda m: f"PROPERTY sim/{m.group(1)} {vals[m.group(1)]}", text)
    if n != 4:
        head = "".join(f"PROPERTY sim/{k} {v}\n" for k, v in vals.items())
        out = head + BOUND_RE.sub("", text)
    if not re.search(r"^DIVISIONS\s", out, re.M):
        # WED writes 32 point-pool divisions per tile; DSFTool's default 8 rounds coordinates by ~0.15 m
        out = "DIVISIONS 32\n" + out
    return out


def tile_path(south: int, west: int) -> str:
    """Earth nav data relative path: +40+020/+48+025.dsf."""
    s10, w10 = math.floor(south / 10) * 10, math.floor(west / 10) * 10
    return f"{s10:+03d}{w10:+04d}/{south:+03d}{west:+04d}.dsf"


def _backup(p: Path, stamp: str) -> Path:
    b = p.with_name(f"{p.name}.bak_gwup_{stamp}")
    shutil.copy2(p, b)
    return b


def export(icao: str, dest: Path, src: str = "work", force: bool = False, with_wed: bool = False,
           dry_run: bool = False) -> list[str]:
    """Write the pack; returns report lines. Raises SystemExit on anything that needs a decision."""
    dat, txt, label = source_files(icao, src)
    report = [f"{icao}: from {label} -> {dest}"]
    end = dest / "Earth nav data"
    plan: list[tuple[Path, bytes]] = [(end / "apt.dat", dat.read_bytes())]

    if txt is not None and txt.stat().st_size:
        text = txt.read_text(encoding="utf-8")
        ts = tiles(text)
        if len(ts) > 1:
            raise SystemExit(f"the layout spans {len(ts)} DSF tiles {sorted(ts)}: split it by hand, "
                             "gwup builds one tile")
        if ts:
            (south, west), = ts
            rel = tile_path(south, west)
            dsf_out = end / rel
            plan.append((dsf_out, b""))   # compiled below
            report.append(f"DSF tile {rel}")
            other = [p for p in end.glob("*/*.dsf") if p.resolve() != dsf_out.resolve()] if end.exists() else []
            if other:
                report.append("WARNING: other DSF tiles stay in the pack (not from this layout): "
                              + ", ".join(str(p.relative_to(dest)) for p in other))
    else:
        text = None
        report.append("no DSF in the source: apt.dat only")

    wed_src = config.airport_dir(icao) / "package" / "earth.wed.xml"
    if with_wed:
        if not wed_src.exists():
            raise SystemExit(f"--wed: {wed_src} not found")
        plan.append((dest / "earth.wed.xml", wed_src.read_bytes()))
        st = state.load(icao)
        imported = st.get("wed_imported", {}).get("work_hash")
        if src == "work" and imported != state.work_hash(icao):
            report.append("WARNING: work/ changed after the last wed-import: earth.wed.xml is the older WED "
                          "project; open the pack in WED and re-import, or export without --wed")
        elif src != "work":
            report.append("WARNING: earth.wed.xml is the last WED session of the package, check it "
                          "matches the chosen source")

    existing = [p for p, _ in plan if p.exists()]
    if existing and not force:
        raise SystemExit("already in the pack (use --force; they are backed up first): "
                         + ", ".join(str(p.relative_to(dest)) for p in existing))
    if dry_run:
        return report + [f"would write {p.relative_to(dest)}" for p, _ in plan]

    stamp = time.strftime("%Y%m%d-%H%M%S")
    for p in existing:
        report.append(f"backup {_backup(p, stamp).relative_to(dest)}")
    for p, data in plan:
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix == ".dsf":
            tmp = p.with_name(p.stem + ".gwup_tmp.txt")
            tmp.write_text(tile_text(text, south, west), encoding="utf-8")
            r = subprocess.run([str(config.DSFTOOL_EXE), "--text2dsf", str(tmp), str(p)],
                               capture_output=True, text=True)
            tmp.unlink(missing_ok=True)
            if r.returncode != 0 or not p.exists():
                raise SystemExit(f"DSFTool --text2dsf failed:\n{r.stdout}\n{r.stderr}")
        else:
            p.write_bytes(data)
        report.append(f"wrote {p.relative_to(dest)}")
    return report
