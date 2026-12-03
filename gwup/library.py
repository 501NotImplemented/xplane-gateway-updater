"""Whitelist of Laminar Research library paths that the Scenery Gateway accepts.

Built from X-Plane's own Resources/default scenery/*/library.txt:
EXPORT* lines inside PUBLIC sections (with a date already reached) are allowed;
PRIVATE and DEPRECATED sections are not, matching WED's Gateway export target.
"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path

from . import config

EXPORT_KEYS = {"EXPORT", "EXPORT_EXTEND", "EXPORT_RATIO", "EXPORT_SEASON", "EXPORT_BACKUP",
               "EXPORT_EXCLUDE", "EXPORT_EXCLUDE_SEASON"}
# Assets that are not in library.txt but are fine on the Gateway.
BUILTIN_OK = {"lib/g10/roads.net", "lib/g10/roads_EU.net"}


def _virtual_path(tokens: list[str]) -> str | None:
    k = tokens[0]
    if k == "EXPORT_RATIO" and len(tokens) >= 3:
        return tokens[2]
    if k in ("EXPORT_SEASON", "EXPORT_EXCLUDE_SEASON") and len(tokens) >= 3:
        return tokens[2]
    return tokens[1] if len(tokens) >= 2 else None


def build(today: _dt.date | None = None) -> dict[str, str]:
    """Return {virtual_path: status} with status public|private|deprecated|embargoed."""
    today = today or _dt.date.today()
    status: dict[str, str] = {}
    for lib in sorted(config.DEFAULT_SCENERY.glob("*/library.txt")):
        state = "public"
        for raw in lib.read_text(encoding="utf-8", errors="replace").splitlines():
            t = raw.split()
            if not t:
                continue
            k = t[0]
            if k == "PUBLIC":
                state = "public"
                if len(t) > 1 and t[1].isdigit():
                    d = _dt.datetime.strptime(t[1], "%Y%m%d").date()
                    state = "public" if d <= today else "embargoed"
            elif k == "PRIVATE":
                state = "private"
            elif k == "DEPRECATED":
                state = "deprecated"
            elif k in EXPORT_KEYS:
                vp = _virtual_path(t)
                if not vp:
                    continue
                prev = status.get(vp)
                # A path exported publicly anywhere counts as public.
                if prev != "public":
                    status[vp] = state
    for p in BUILTIN_OK:
        status[p] = "public"
    return status


def load() -> dict[str, str]:
    cache = config.CACHE_DIR / "laminar_library.json"
    libs = list(config.DEFAULT_SCENERY.glob("*/library.txt"))
    newest = max((p.stat().st_mtime for p in libs), default=0)
    if cache.exists() and cache.stat().st_mtime >= newest and \
            _dt.date.fromtimestamp(cache.stat().st_mtime) == _dt.date.today():
        return json.loads(cache.read_text(encoding="utf-8"))
    data = build()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data), encoding="utf-8")
    return data


def classify(assets: set[str]) -> dict[str, list[str]]:
    lib = load()
    out: dict[str, list[str]] = {"public": [], "private": [], "deprecated": [], "embargoed": [], "unknown": []}
    for a in sorted(assets):
        out[lib.get(a, "unknown")].append(a)
    return out


def search(term: str, limit: int = 60) -> list[str]:
    """Public Laminar paths containing every whitespace-separated word of term."""
    words = term.lower().split()
    lib = load()
    hits = [p for p, s in lib.items() if s == "public" and all(w in p.lower() for w in words)]
    return sorted(hits)[:limit]
