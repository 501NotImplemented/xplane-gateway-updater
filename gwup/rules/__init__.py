"""Moderator rules: definitions live as plain text files in rules/ (see rules/README.md),
the code behind them in checks.py.

A rule file names a check from checks.py and its parameters; a rule without a check is a
manual checklist item (printed by `gwup rules` and in REVIEW.md). Rules are loaded from the
repository's rules/ folder and then from every folder in GWUP_RULES_DIRS (separated by the
OS path separator); a later file with the same id replaces the earlier one, and
`severity: off` switches a rule off.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import config
from .checks import CHECKS
from .geometry import Frame, _boundary_xy

SEVERITIES = ("error", "warning", "manual", "off")
KNOWN = {"id", "title", "severity", "check", "fix", "more", "keywords", "source", "description"}
LIST_PARAMS = {"assets", "keywords"}


@dataclass
class Rule:
    id: str
    severity: str
    title: str                       # the moderator's wording, paraphrased
    fix: str = ""                    # what to do instead
    check: str | None = None         # name of a check in checks.py; None = manual
    params: dict = field(default_factory=dict)
    keywords: list[str] = field(default_factory=list)   # words that find this rule in moderator comments
    source: str = ""
    more: str = ""                   # link to a guide
    description: str = ""
    file: str = ""


class RuleFileError(ValueError):
    pass


def _value(key: str, v):
    """List values: separated by | (or by commas when there is no |)."""
    if isinstance(v, str) and key in LIST_PARAMS:
        return [x.strip() for x in v.split("|" if "|" in v else ",") if x.strip()]
    return v


def _make(d: dict, file: str) -> Rule:
    d = {str(k).strip().lower(): v for k, v in d.items()}
    rid = str(d.get("id") or Path(file).stem).strip()
    chk = (d.get("check") or "").strip() or None
    sev = str(d.get("severity") or ("warning" if chk else "manual")).strip().lower()
    if sev not in SEVERITIES:
        raise RuleFileError(f"{file}: severity must be one of {', '.join(SEVERITIES)}, not '{sev}'")
    if chk and chk not in CHECKS:
        raise RuleFileError(f"{file}: unknown check '{chk}' (see `gwup rules --checks`)")
    if not chk and sev in ("error", "warning"):
        raise RuleFileError(f"{file}: an {sev} rule needs a check; without one use severity: manual")
    if not d.get("title"):
        raise RuleFileError(f"{file}: the rule has no title (a '# ...' line or 'title:')")
    params = {k: _value(k, v) for k, v in d.items() if k not in KNOWN}
    if chk:
        unknown = set(params) - set(CHECKS[chk]["params"])
        if unknown:
            raise RuleFileError(f"{file}: check '{chk}' has no parameter(s) {', '.join(sorted(unknown))}; "
                                f"it takes: {', '.join(CHECKS[chk]['params']) or 'none'}")
    kw = _value("keywords", d.get("keywords") or [])
    return Rule(rid, sev, str(d["title"]).strip(), str(d.get("fix") or "").strip(), chk, params,
                list(kw), str(d.get("source") or "").strip(), str(d.get("more") or "").strip(),
                str(d.get("description") or "").strip(), file)


_KEY = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)\s*:\s*(.*)$")


def parse_text(text: str, file: str) -> Rule:
    """A Markdown/plain-text rule: '# Title', then 'key: value' lines, then free text.
    A 'Fix:' line may stand anywhere."""
    d: dict = {}
    body: list[str] = []
    in_header = True
    for line in text.splitlines():
        s = line.strip()
        if not d.get("title") and s.startswith("# "):
            d["title"] = s[2:].strip()
            continue
        m = _KEY.match(s.replace("**", ""))
        if m and (in_header or m.group(1).lower() in ("fix", "more")):
            d[m.group(1).lower()] = m.group(2).strip()
            continue
        if s and not s.startswith("<!--"):
            in_header = False
        body.append(line)
    d.setdefault("description", "\n".join(body).strip())
    return _make(d, file)


def parse_json(text: str, file: str) -> list[Rule]:
    data = json.loads(text)
    items = data.get("rules", [data]) if isinstance(data, dict) else data
    return [_make(x, file) for x in items]


def rule_dirs() -> list[Path]:
    dirs = [config.REPO_ROOT / "rules"]
    dirs += [Path(p).expanduser() for p in os.environ.get("GWUP_RULES_DIRS", "").split(os.pathsep) if p]
    return dirs


def load(dirs: list[Path] | None = None) -> list[Rule]:
    rules: dict[str, Rule] = {}
    for d in dirs or rule_dirs():
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir()):
            if f.name.lower() in ("readme.md", "template.md") or f.name.startswith(("_", ".")):
                continue
            text = f.read_text(encoding="utf-8")
            if f.suffix.lower() == ".json":
                found = parse_json(text, f.name)
            elif f.suffix.lower() in (".md", ".txt"):
                found = [parse_text(text, f.name)]
            else:
                continue
            for r in found:
                rules[r.id] = r
    return [r for r in rules.values() if r.severity != "off"]


def automatic() -> list[Rule]:
    return [r for r in load() if r.check]


def manual() -> list[Rule]:
    return [r for r in load() if not r.check]


class Ctx:
    def __init__(self, apt, dsf, meta):
        self.apt, self.dsf, self.meta = apt, dsf, meta
        pts = apt.all_points()
        lat0 = sum(p[0] for p in pts) / len(pts) if pts else 0.0
        lon0 = sum(p[1] for p in pts) / len(pts) if pts else 0.0
        self.fr = Frame(lat0, lon0)
        self.bnd = _boundary_xy(self)


def run(apt, dsf, meta=None) -> tuple[list[str], list[str]]:
    ctx = Ctx(apt, dsf, meta)
    errors, warnings = [], []
    for r in automatic():
        try:
            found = CHECKS[r.check]["fn"](ctx, r.params)
        except Exception as e:  # noqa: BLE001 - a broken heuristic must not hide the others
            warnings.append(f"[{r.id}] rule failed: {e}")
            continue
        for f in found:
            (errors if r.severity == "error" else warnings).append(f"[{r.id}] {f}")
    return errors, warnings


def describe() -> str:
    lines = []
    for r in sorted(load(), key=lambda r: (SEVERITIES.index(r.severity), r.id)):
        how = f"check {r.check}" + (f" {r.params}" if r.params else "") if r.check else "manual"
        lines.append(f"{r.severity:8} {r.id:28} {r.title}\n{'':37}fix: {r.fix}\n{'':37}{how}  ({r.file})")
    return "\n".join(lines)


def describe_checks() -> str:
    lines = []
    for name, c in sorted(CHECKS.items()):
        lines.append(f"{name}: {c['doc']}")
        for k, v in c["params"].items():
            lines.append(f"    {k}: {v}")
    return "\n".join(lines)


def lint() -> list[str]:
    """Problems in the rule files (empty = all fine)."""
    problems = []
    for d in rule_dirs():
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir()):
            if f.suffix.lower() not in (".md", ".txt", ".json") or f.name.lower() in ("readme.md", "template.md"):
                continue
            try:
                (parse_json if f.suffix.lower() == ".json" else parse_text)(f.read_text(encoding="utf-8"), f.name)
            except (RuleFileError, json.JSONDecodeError) as e:
                problems.append(str(e))
    return problems
