"""Per-airport pipeline state and the approval gate.

status.json records content hashes, so an approval or a WED validation only counts for
exactly the files that were reviewed/validated. Any later edit invalidates both.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from . import config


def _path(icao: str) -> Path:
    return config.airport_dir(icao) / "status.json"


def load(icao: str) -> dict:
    p = _path(icao)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save(icao: str, st: dict) -> None:
    _path(icao).write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf-8")


def mark(icao: str, step: str, **data) -> dict:
    st = load(icao)
    st[step] = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **data}
    save(icao, st)
    return st


def content_hash(icao: str) -> str:
    base = config.airport_dir(icao)
    h = hashlib.sha256()
    for p in (base / "work" / f"{icao}.dat", base / "work" / f"{icao}.txt",
              base / "package" / "earth.wed.xml"):
        h.update(p.name.encode())
        h.update(p.read_bytes() if p.exists() else b"<missing>")
    return h.hexdigest()[:16]


def work_hash(icao: str) -> str:
    base = config.airport_dir(icao)
    h = hashlib.sha256()
    for p in (base / "work" / f"{icao}.dat", base / "work" / f"{icao}.txt"):
        h.update(p.read_bytes() if p.exists() else b"<missing>")
    return h.hexdigest()[:16]
