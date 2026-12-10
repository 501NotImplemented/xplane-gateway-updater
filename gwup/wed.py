"""WED integration: package junction, launching, scenery-ID patch, validation report.

WED has no headless mode (only --package and --gateway_api_url), so the GUI steps
(Import from Gateway, Validate, Save, Upload) are done in WED itself — by the user or
by Claude through computer use. This module does everything around them.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import config, gateway, localgw


def package_dir(icao: str) -> Path:
    return config.airport_dir(icao) / "package"


def link_path(icao: str) -> Path:
    return config.CUSTOM_SCENERY / config.package_name(icao)


def is_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq WED.exe", "/NH"],
                         capture_output=True, text=True).stdout
    return "WED.exe" in out


def running_cmdlines() -> list[str]:
    """Command lines of running WED processes (empty if none or unreadable)."""
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='WED.exe'\" | "
          "ForEach-Object { $_.CommandLine }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [l.strip() for l in out.splitlines() if l.strip()]


def ensure_package(icao: str, fresh: bool = False) -> Path:
    """airports/<ICAO>/package, exposed to WED as Custom Scenery/GWUP_<ICAO> (junction)."""
    pkg = package_dir(icao)
    if fresh and pkg.exists():
        if is_running():
            raise RuntimeError("close WED before resetting the package")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        pkg.rename(pkg.with_name(f"package_{stamp}"))
    pkg.mkdir(parents=True, exist_ok=True)
    link = link_path(icao)
    if not link.exists():
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(pkg)], check=True,
                       capture_output=True)
    return pkg


def remove_link(icao: str) -> None:
    link = link_path(icao)
    if link.exists():
        subprocess.run(["cmd", "/c", "rmdir", str(link)], check=True)  # removes the junction only


def launch(icao: str, gateway_url: str | None = None) -> subprocess.Popen:
    # WED's CmdLine parser (src/Utils/CmdLine.cpp) only understands --key=value.
    args = [str(config.WED_EXE), f"--package={config.package_name(icao)}"]
    if gateway_url:
        args.append(f"--gateway_api_url={gateway_url}")
    return subprocess.Popen(args, cwd=str(config.WED_EXE.parent))


def _gw_cache_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "wed_file_cache" / "scenery_packs" / "GatewayImport"


@contextlib.contextmanager
def isolated_gateway_cache(icao: str):
    """WED caches Gateway JSON by file path, not by URL: hide the real cache during a
    local-gateway session and restore it afterwards, so neither side sees the other's data."""
    cache = _gw_cache_dir()
    names = ["airports", "airports.cache_object_info", icao.upper()]
    backup = cache.parent / f"gwup_backup_{icao.upper()}"
    if backup.exists():  # leftover from a crashed session: restore it first
        _restore(cache, backup, names)
    backup.mkdir(parents=True, exist_ok=True)
    for n in names:
        if (cache / n).exists():
            shutil.move(str(cache / n), str(backup / n))
    try:
        yield
    finally:
        _restore(cache, backup, names)


def _restore(cache: Path, backup: Path, names: list[str]) -> None:
    for n in names:
        p = cache / n
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
        if (backup / n).exists():
            shutil.move(str(backup / n), str(p))
    shutil.rmtree(backup, ignore_errors=True)


def import_session(icao: str) -> bool:
    """Serve the work copy on a local Gateway and run WED against it until WED exits.
    Returns False when WED was closed without File > Save (the import leftovers are removed then)."""
    if is_running():
        raise RuntimeError("WED is already running - close it first (it must start with the local gateway URL)")
    ensure_package(icao)
    with isolated_gateway_cache(icao):
        _import_session(icao)
    print("WED Gateway cache restored.", flush=True)
    if not wed_xml(icao).exists():
        removed = remove_import_leftovers(icao)
        print(f"NOT SAVED: no earth.wed.xml in the package. Removed leftovers: {', '.join(removed) or '-'}",
              flush=True)
        return False
    print(patch_scenery_id(icao))
    return True


def remove_import_leftovers(icao: str) -> list[str]:
    """Files WED writes during 'Import from Gateway' (and Validate) that break the next import
    when no earth.wed.xml was saved next to them."""
    removed = []
    for name in (f"{icao}.dat", f"{icao}.txt", f"{icao}.zip", "validation_report.txt"):
        p = package_dir(icao) / name
        if p.exists():
            p.unlink()
            removed.append(name)
    return removed


def _import_session(icao: str) -> None:
    srv, port = localgw.serve(icao)
    url = f"http://127.0.0.1:{port}/apiv1/"
    info = json.loads((config.airport_dir(icao) / "localgw.json").read_text())
    print(f"local gateway {url}  synthetic scenery id {info['synthetic_scenery_id']}", flush=True)
    proc = launch(icao, url)
    print(f"WED started (pid {proc.pid}). In WED: File > Import from Gateway > {icao} > newest "
          "version (gwup-local) > Import; select the airport > Airport > Mow Grass (if not mowed yet); "
          "File > Save (Ctrl+S); File > Validate; close WED without saving again.", flush=True)
    proc.wait()
    srv.shutdown()
    print("WED closed.", flush=True)


def wed_xml(icao: str) -> Path:
    return package_dir(icao) / "earth.wed.xml"


def patch_scenery_id(icao: str) -> str:
    """Point the airport's scenery_id at the real Gateway parent (replaces synthetic IDs)."""
    if is_running():
        raise RuntimeError("close WED first (it would overwrite the file on save)")
    p = wed_xml(icao)
    if not p.exists():
        raise FileNotFoundError(f"{p} - import and save in WED first")
    parent = gateway.load_meta(icao)["parent_scenery_id"]
    if parent is None:  # new airport: no Gateway parent (WED's "none" value)
        parent = -1
    text = p.read_text(encoding="utf-8")
    pat = re.compile(r'(<airport\b[^>]*?\bscenery_id=")(-?\d+)(")')
    found = pat.findall(text)
    if not found:
        raise RuntimeError("no <airport scenery_id=...> attribute found in earth.wed.xml")
    old = sorted({m[1] for m in found})
    new_text = pat.sub(lambda m: m.group(1) + str(parent) + m.group(3), text)
    if new_text != text:
        st = p.stat()
        bak = p.with_suffix(".xml.gwup.bak")
        bak.write_text(text, encoding="utf-8")
        p.write_text(new_text, encoding="utf-8")
        # metadata-only fix: keep WED's save time, so a validation done after that save stays current
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.utime(bak, ns=(st.st_atime_ns, st.st_mtime_ns))
    return f"scenery_id {', '.join(old)} -> {parent}"


def validation_report(icao: str) -> dict:
    """Parse validation_report.txt written by WED > Validate (empty file = clean)."""
    p = package_dir(icao) / "validation_report.txt"
    if not p.exists():
        return {"exists": False, "errors": [], "warnings": []}
    lines = [l.strip() for l in p.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
    warnings = [l for l in lines if l.endswith("(warning only)")]
    errors = [l for l in lines if l not in warnings]
    return {"exists": True, "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime)),
            "errors": errors, "warnings": warnings}


def copy_to_clipboard(text: str) -> None:
    import base64  # pass the text encoding-independently (the console code page may not cover it)
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Set-Clipboard -Value ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}')))"],
                   check=True)
