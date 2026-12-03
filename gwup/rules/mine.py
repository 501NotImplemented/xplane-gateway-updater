"""Collect Gateway moderator comments and see which ones the rules already cover.

    gwup rules --collect [--min-submissions 4]   # public airport pages -> <cache>/moderator/comments.jsonl
    gwup rules --mine [comments.jsonl]           # coverage per rule + frequent phrases nobody covers yet

The comments are public text on gateway.x-plane.com/scenery/page/<ICAO>. Collection is polite
(one page per second) and resumable; it keeps only moderator ("M") comments that are not
boilerplate ("Approved by moderator." etc.).
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from collections import Counter
from pathlib import Path

from .. import config

COMMENT = re.compile(r'\{"CommentId":(\d+),"SceneryId":(\d+),"UserId":(\d+),"DateAdded":"([^"]+)",'
                     r'"Comments":("(?:[^"\\]|\\.)*"),"CommentType":"(\w)"')
STATUS = re.compile(r'"SceneryId":(\d+),[^{}]{0,400}?"Status":"([A-Za-z ]+)"')
BOILER = re.compile(r"^\s*$")
# status phrases the moderator adds to many comments; removed before matching
NOISE = re.compile(r"(correction:\s*)?(accepted|approved) by moderator,?( but not yet evaluated)?( pending review in sim)?"
                   r"|artist has (submitted|uploaded) a newer version|(see )?photo on gateway|manually recommended by"
                   r" moderator[^.]*|outstanding\s*!*|(very )?nice\s*!*|pending review in sim|declined per artist request"
                   r"|all issues fixed by submission \d+[^.]*|\[\d+\]", re.I)
STOP = set("""a an the and or of to in on at for with by from is are be been was were it its this that these those
as not no please you your we our there their here have has had do does did can could should would will
use used using also all any more most other some such than then so if into out up down over only very
airport scenery submission thank thanks hi hello""".split())


def default_dir() -> Path:
    return config.CACHE_DIR / "moderator"


def collect(out_dir: Path | None = None, min_submissions: int = 4, limit: int | None = None,
            moderator_id: str | None = None) -> Path:
    out_dir = out_dir or default_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    ua = {"User-Agent": config.USER_AGENT}
    req = urllib.request.Request(f"{config.GATEWAY_API}/airports", headers=ua)
    airports = json.loads(urllib.request.urlopen(req, timeout=120).read())["airports"]
    todo = sorted((a for a in airports if (a.get("SubmissionCount") or 0) >= min_submissions
                   and not a.get("ExcludeSubmissions")), key=lambda a: -(a.get("SubmissionCount") or 0))
    seen_f, out_f = out_dir / "seen.txt", out_dir / "comments.jsonl"
    seen = set(seen_f.read_text().split()) if seen_f.exists() else set()
    todo = [a for a in todo if a["AirportCode"] not in seen][:limit]
    print(f"{len(todo)} airport page(s) to read -> {out_f}")
    with open(out_f, "a", encoding="utf-8") as fo, open(seen_f, "a") as fs:
        for i, a in enumerate(todo):
            icao = a["AirportCode"]
            try:
                r = urllib.request.Request(f"https://gateway.x-plane.com/scenery/page/{icao}", headers=ua)
                html = urllib.request.urlopen(r, timeout=60).read().decode("utf-8", "replace")
            except Exception as e:  # noqa: BLE001
                print(icao, "error:", e)
                time.sleep(5)
                continue
            status = {int(s): st for s, st in STATUS.findall(html)}
            found = {}
            for cid, sid, uid, date, text, ctype in COMMENT.findall(html):
                t = json.loads(text)
                if ctype != "M" or (moderator_id and uid != moderator_id) or not t.strip():
                    continue
                found[cid] = {"icao": icao, "scenery": int(sid), "user": int(uid), "date": date,
                              "status": status.get(int(sid)), "text": t}
            for c in found.values():
                fo.write(json.dumps(c, ensure_ascii=False) + "\n")
            fo.flush()
            fs.write(icao + "\n")
            fs.flush()
            if i % 50 == 0:
                print(f"{i}/{len(todo)} {icao}: {len(found)}")
            time.sleep(1.0)
    return out_f


def load_comments(path: Path) -> list[dict]:
    out, seen = [], set()
    for line in path.read_text(encoding="utf-8").splitlines():
        c = json.loads(line)
        t = re.sub(r"\s+", " ", c["text"]).strip()
        if len(re.sub(r"[\s.!,;:-]+", " ", NOISE.sub(" ", t)).strip()) < 15:
            continue
        key = t.lower()
        if key in seen:          # the same text pasted on many airports counts once per airport
            key = f"{c.get('icao')}|{key}"
        seen.add(key)
        out.append({**c, "text": t})
    return out


def _covers(rule, text: str) -> bool:
    low = re.sub(r"\d+", "#", text.lower())      # keywords write numbers as #
    return any(k.lower() in low for k in rule.keywords)


def _phrases(texts: list[str], n: int) -> Counter:
    cnt = Counter()
    for t in texts:
        t = NOISE.sub(" ", t)
        words = [w for w in re.findall(r"[a-z][a-z0-9_/'-]+", t.lower())]
        grams = set()
        for i in range(len(words) - n + 1):
            g = words[i:i + n]
            if g[0] in STOP or g[-1] in STOP:
                continue
            grams.add(" ".join(g))
        cnt.update(grams)
    return cnt


def mine(rules: list, path: Path, since: str = "", examples: int = 2) -> str:
    comments = [c for c in load_comments(path) if c.get("date", "") >= since]
    lines = [f"# Moderator comments vs rules", "",
             f"{len(comments)} substantive comment(s) from {len({c['icao'] for c in comments})} airport(s)"
             + (f" since {since}" if since else "") + f" ({path.name}).", "",
             "| Rule | Severity | Comments | Example |", "| --- | --- | --: | --- |"]
    covered = set()
    for r in sorted(rules, key=lambda r: r.id):
        hits = [c for c in comments if r.keywords and _covers(r, c["text"])]
        covered.update(id(c) for c in hits)
        ex = hits[-1]["text"][:140].replace("|", "/") if hits else ""
        lines.append(f"| {r.id} | {r.severity} | {len(hits)} | {ex} |")
    rest = [c for c in comments if id(c) not in covered]
    lines += ["", f"## Not covered by any rule: {len(rest)} comment(s)", "",
              "Frequent phrases (candidates for new rules or new keywords):", ""]
    for n in (3, 2):
        for g, k in _phrases([c["text"] for c in rest], n).most_common(25):
            if k >= 5:
                lines.append(f"- `{g}` - {k}")
    lines += ["", "Most recent uncovered comments:", ""]
    for c in sorted(rest, key=lambda c: c.get("date", ""), reverse=True)[:40]:
        lines.append(f"- {c.get('date', '')[:10]} {c.get('icao')}: {c['text'][:300]}")
    return "\n".join(lines) + "\n"
