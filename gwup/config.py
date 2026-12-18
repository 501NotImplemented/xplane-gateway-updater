"""Paths and constants.

Nothing machine-specific is hard-coded. Each setting is resolved in this order:

1. environment variable (``GWUP_XPLANE_ROOT``, ``GWUP_WED_EXE``, ``GWUP_DSFTOOL_EXE``,
   ``GWUP_AIRPORTS_DIR``, ``GWUP_CACHE_DIR``);
2. a TOML config file: ``$GWUP_CONFIG``, else ``gwup.toml`` in the repository root
   (git-ignored), else ``<user config dir>/gwup/config.toml``;
3. auto-detection: X-Plane from the installer's ``x-plane_install_12.txt``, WED and
   DSFTool from ``PATH`` or the X-Plane ``Utilities`` folder.

Run ``gwup config`` to see what was resolved and where it came from;
``gwup config --init`` writes a ``gwup.toml`` template.
"""
from __future__ import annotations

import os
import shutil
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

GATEWAY_API = "https://gateway.x-plane.com/apiv1"
USER_AGENT = "gwup/0.4 (X-Plane Scenery Gateway airport updater)"

# Prefix of the scenery folder (junction/symlink) that WED opens for an airport.
PACKAGE_PREFIX = "GWUP_"

KEYS = {  # config key -> environment variable
    "xplane_root": "GWUP_XPLANE_ROOT",
    "wed_exe": "GWUP_WED_EXE",
    "dsftool_exe": "GWUP_DSFTOOL_EXE",
    "airports_dir": "GWUP_AIRPORTS_DIR",
    "cache_dir": "GWUP_CACHE_DIR",
}


def _user_config_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


def config_file() -> Path | None:
    for p in (os.environ.get("GWUP_CONFIG"), REPO_ROOT / "gwup.toml",
              _user_config_dir() / "gwup" / "config.toml"):
        if p and Path(p).is_file():
            return Path(p)
    return None


def _file_values() -> dict:
    p = config_file()
    if not p:
        return {}
    with open(p, "rb") as f:
        data = tomllib.load(f)
    return {k: v for k, v in data.items() if k in KEYS and v}


def _xplane_install_files() -> list[Path]:
    """X-Plane's installer records install folders in these preference files."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Preferences"
    else:
        base = Path.home() / ".x-plane"
    return [base / "x-plane_install_12.txt"]


def _detect_xplane() -> Path | None:
    for f in _xplane_install_files():
        if f.is_file():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                p = Path(line.strip())
                if line.strip() and (p / "Resources" / "default scenery").is_dir():
                    return p
    return None


def _detect_tool(names: list[str], root: Path | None) -> Path | None:
    for n in names:
        w = shutil.which(n)
        if w:
            return Path(w)
    if root and (root / "Utilities").is_dir():
        for n in names:
            hits = sorted((root / "Utilities").rglob(n))
            if hits:
                return hits[0]
    return None


def _resolve() -> dict[str, tuple[Path | None, str]]:
    fv = _file_values()
    out: dict[str, tuple[Path | None, str]] = {}

    def pick(key):
        env = os.environ.get(KEYS[key])
        if env:
            return Path(env).expanduser(), f"env {KEYS[key]}"
        if key in fv:
            return Path(fv[key]).expanduser(), f"config {config_file()}"
        return None, ""

    for key in KEYS:
        out[key] = pick(key)
    if out["xplane_root"][0] is None:
        out["xplane_root"] = (_detect_xplane(), "auto (x-plane_install_12.txt)")
    root = out["xplane_root"][0]
    exe = ".exe" if sys.platform == "win32" else ""
    if out["wed_exe"][0] is None:
        out["wed_exe"] = (_detect_tool([f"WED{exe}", "WorldEditor" + exe], root), "auto")
    if out["dsftool_exe"][0] is None:
        out["dsftool_exe"] = (_detect_tool([f"DSFTool{exe}"], root), "auto")
    if out["airports_dir"][0] is None:
        out["airports_dir"] = (REPO_ROOT / "airports", "default")
    if out["cache_dir"][0] is None:
        out["cache_dir"] = (REPO_ROOT / ".cache", "default")
    return out


_RESOLVED = _resolve()


class ConfigError(SystemExit):
    pass


def get(key: str) -> Path:
    p, _ = _RESOLVED[key]
    if p is None:
        raise ConfigError(
            f"gwup: '{key}' is not configured and could not be detected. Set {KEYS[key]} or add "
            f"'{key} = \"...\"' to gwup.toml (run: python -m gwup config --init).")
    return p


def describe() -> list[tuple[str, str, str]]:
    return [(k, str(p) if p else "(not found)", src) for k, (p, src) in _RESOLVED.items()]


TEMPLATE = """# gwup local configuration. This file is git-ignored: keep machine paths here only.
# Any key may be left out; gwup then uses the GWUP_* environment variable or auto-detection.

# xplane_root  = "/path/to/X-Plane 12"
# wed_exe      = "/path/to/WED.exe"
# dsftool_exe  = "/path/to/DSFTool.exe"
# airports_dir = "/path/to/working/airports"   # default: <repo>/airports
# cache_dir    = "/path/to/cache"              # default: <repo>/.cache
"""


def init_file() -> Path:
    p = REPO_ROOT / "gwup.toml"
    if not p.exists():
        p.write_text(TEMPLATE, encoding="utf-8")
    return p


# Lazily resolved module attributes (kept for the existing call sites).
_ATTRS = {
    "XPLANE_ROOT": lambda: get("xplane_root"),
    "WED_EXE": lambda: get("wed_exe"),
    "DSFTOOL_EXE": lambda: get("dsftool_exe"),
    "AIRPORTS_DIR": lambda: get("airports_dir"),
    "CACHE_DIR": lambda: get("cache_dir"),
    "DEFAULT_SCENERY": lambda: get("xplane_root") / "Resources" / "default scenery",
    "CUSTOM_SCENERY": lambda: get("xplane_root") / "Custom Scenery",
}


def __getattr__(name: str):
    if name in _ATTRS:
        return _ATTRS[name]()
    raise AttributeError(name)


def airport_dir(icao: str) -> Path:
    return get("airports_dir") / icao.upper()


def readable_name(name: str, limit: int = 40) -> str:
    """Airport name as a folder-safe ASCII suffix: 'Vadul lui Vodă' -> 'Vadul_lui_Voda'."""
    import re
    import unicodedata
    ascii_ = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", ascii_).strip("_")[:limit].rstrip("_")


def airport_name(icao: str) -> str:
    """Name from the airport's apt.dat header (work/, else original/); '' if none is there yet."""
    base = airport_dir(icao)
    for f in (base / "work" / f"{icao.upper()}.dat", base / "original" / f"{icao.upper()}.dat"):
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    t = line.split()
                    if len(t) >= 5 and t[0] in ("1", "16", "17"):
                        return " ".join(t[5:])
        except OSError:
            continue
    return ""


def package_name(icao: str) -> str:
    """Scenery folder WED opens: GWUP_<ICAO>_<Name>, so the ID is readable in WED's package list."""
    suffix = readable_name(airport_name(icao))
    return f"{PACKAGE_PREFIX}{icao.upper()}" + (f"_{suffix}" if suffix else "")
