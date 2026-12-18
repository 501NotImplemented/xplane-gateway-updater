"""Read-only access to the public Scenery Gateway API v1.

Uploading is deliberately NOT implemented here: Laminar asks that uploads go through
WED's own uploader (direct API use may get the account banned). See wed.py / SKILL.md.
"""
from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path

import requests

from . import config

_session = requests.Session()
_session.headers["User-Agent"] = config.USER_AGENT


def _get(path: str) -> dict:
    r = _session.get(f"{config.GATEWAY_API}/{path}", timeout=90)
    r.raise_for_status()
    return r.json()


def airport(icao: str) -> dict:
    try:
        return _get(f"airport/{icao.upper()}")["airport"]
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            raise SystemExit(f"{icao.upper()}: no scenery on the Gateway (unknown ID, or the airport is "
                             f"'Awaiting Scenery'). For a new airport use: gwup new {icao.upper()}") from None
        raise


def airport_or_none(icao: str) -> dict | None:
    """The airport record, or None while it has no scenery on the Gateway (404, 'Awaiting Scenery')."""
    try:
        return _get(f"airport/{icao.upper()}")["airport"]
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            return None
        raise


def scenery(scenery_id: int | str) -> dict:
    return _get(f"scenery/{scenery_id}")["scenery"]


def scenery_files(scenery_id: int | str) -> dict[str, Path]:
    """The top-level .dat/.txt files of one Gateway scenery version, downloaded once into
    <cache_dir>/scenery/<id>/ (a version never changes after upload, so the cache never expires)."""
    folder = config.get("cache_dir") / "scenery" / str(int(scenery_id))
    done = folder / ".complete"
    if not done.exists():
        sc = scenery(scenery_id)
        blob = zipfile.ZipFile(io.BytesIO(base64.b64decode(sc.pop("masterZipBlob"))))
        folder.mkdir(parents=True, exist_ok=True)
        for name in blob.namelist():
            if name.lower().endswith((".dat", ".txt")) and "/" not in name:
                (folder / name).write_bytes(blob.read(name))
        done.write_text(json.dumps({k: sc.get(k) for k in ("sceneryId", "Status", "dateUploaded")}),
                        encoding="utf-8")
    return {p.name: p for p in folder.iterdir() if p.suffix.lower() in (".dat", ".txt")}


def history(apt: dict) -> list[dict]:
    """Submission history, newest first, with moderator comments (useful rejection hints)."""
    rows = []
    for s in apt.get("scenery", []):
        rows.append({k: s.get(k) for k in (
            "sceneryId", "parentId", "userName", "dateUploaded", "type", "Status",
            "artistComments", "moderatorComments")})
    rows.sort(key=lambda r: r.get("dateUploaded") or "", reverse=True)
    return rows


def fetch(icao: str, scenery_id: int | None = None, force: bool = False) -> Path:
    """Download the recommended (or given) scenery into airports/<ICAO>/original and seed work/."""
    icao = icao.upper()
    base = config.airport_dir(icao)
    orig = base / "original"
    work = base / "work"
    if orig.exists() and not force:
        raise FileExistsError(f"{orig} already exists (use --force to re-download)")
    apt = airport(icao)
    if apt.get("checkedOutBy"):
        print(f"WARNING: airport is checked out by {apt['checkedOutBy']} until {apt.get('checkOutEndDate')}")
    sid = scenery_id or apt.get("recommendedSceneryId")
    if not sid:
        raise RuntimeError(f"{icao} has no recommended scenery on the Gateway")
    sc = scenery(sid)
    blob = zipfile.ZipFile(io.BytesIO(base64.b64decode(sc.pop("masterZipBlob"))))
    orig.mkdir(parents=True, exist_ok=True)
    for name in blob.namelist():
        if name.lower().endswith((".dat", ".txt")) and "/" not in name:
            (orig / name).write_bytes(blob.read(name))
    meta = {
        "icao": icao,
        "parent_scenery_id": int(sid),
        "recommended_scenery_id": apt.get("recommendedSceneryId"),
        "airport": {k: v for k, v in apt.items() if k != "scenery"},
        "scenery": sc,
        "history": history(apt),
    }
    (base / "gateway.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    work.mkdir(parents=True, exist_ok=True)
    for f in orig.iterdir():
        target = work / f.name
        if force or not target.exists():
            target.write_bytes(f.read_bytes())
    return base


def load_meta(icao: str) -> dict:
    return json.loads((config.airport_dir(icao) / "gateway.json").read_text(encoding="utf-8"))


def is_still_recommended(icao: str) -> tuple[bool, int | None]:
    """True if nobody published a newer recommended version since our download."""
    meta = load_meta(icao)
    apt = airport_or_none(icao)
    if apt is None:
        if meta.get("new_airport"):
            return True, None   # still not on the Gateway
        raise SystemExit(f"{icao.upper()}: no scenery on the Gateway any more")
    now = apt.get("recommendedSceneryId")
    # compare with the recommended version seen at download, not the parent: an airport
    # whose versions were all declined has no recommended one, and the parent is a declined
    # version (XUK0057). Older gateway.json files lack the key; there parent == recommended.
    then = meta.get("recommended_scenery_id", meta["parent_scenery_id"])
    return now == then, now
