"""Live shows -> one album per show: "Band · YYYY-MM-DD · Venue, City", sets as discs.

`live plan` writes a normal proposal TSV (venue from phish.in / relisten with the source URL as evidence);
`live apply` is `apply` on it. Folders not named by date (official releases) are left alone.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from . import core
from .proposals import proposal_path

DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)[\s_\-.‐]?(0[1-9]|1[0-2])[\s_\-.‐]?(0[1-9]|[12]\d|3[01])(?!\d)")
SHORT = re.compile(r"(?<!\d)(\d{1,2})[_.\-](\d{1,2})[_.\-](\d\d)(?!\d)")
ROMAN = ["", "I", "II", "III", "IV", "V"]
_relisten: dict = {}


def plain_dashes(name: str) -> str:
    return re.sub(r"[‐-―]", "-", name or "")


def show_date(name: str) -> str | None:
    name = plain_dashes(name)
    m = DATE.search(name)
    if m:
        return f"{m[1]}-{m[2]}-{m[3]}"
    m = SHORT.search(name)
    if m and 1 <= int(m[1]) <= 12 and 1 <= int(m[2]) <= 31:
        yy = int(m[3])
        return f"{1900 + yy if yy > 30 else 2000 + yy}-{int(m[1]):02}-{int(m[2]):02}"
    return None


def folder_parts(name: str):
    """-> (date, set number or None, leftover text) for a dated folder name, else None."""
    date = show_date(name)
    if not date:
        return None
    plain = plain_dashes(name)
    m = DATE.search(plain) or SHORT.search(plain)
    rest = name[m.end():].strip(" -_·`\u2010\u2011\u2012\u2013\u2014\u2015")
    s = re.match(r"^(I{1,3}|IV)\b\s*(.*)$", rest)
    return date, (ROMAN.index(s[1]) if s else None), (s[2] if s else rest).strip(" -_,")


def norm(s: str) -> str:
    return core.words(s).replace(" ", "")


def phish(cfg, date):
    return core.http(cfg, f"https://phish.in/api/v2/shows/{date}")


def relisten_slug(cfg, band: str) -> str:
    if not _relisten:
        for a in core.http(cfg, "https://api.relisten.net/api/v2/artists") or []:
            _relisten[norm(a.get("name", ""))] = a.get("slug", "")
    return _relisten.get(norm(band), "")


def venue(cfg, band: str, date: str):
    """-> (venue text, evidence URL, setlist [(set name, [titles])]) or (None, '', [])."""
    if norm(band) == "phish":
        s = phish(cfg, date)
        if s and s.get("venue_name"):
            sets = []
            for t in s.get("tracks", []):
                name = t.get("set_name") or "Set 1"
                if not sets or sets[-1][0] != name:
                    sets.append((name, []))
                sets[-1][1].append(t.get("title", ""))
            return f"{s['venue_name']}, {s.get('venue', {}).get('location', '')}".strip(", "), f"https://phish.in/{date}", sets
    slug = relisten_slug(cfg, band)
    if slug:
        s = core.http(cfg, f"https://api.relisten.net/api/v2/artists/{slug}/shows/{date}")
        v = (s or {}).get("venue") or {}
        if v.get("name"):
            loc = re.sub(r",\s*USA$", "", v.get("location") or "")
            y, m, d = date.split("-")
            return f"{v['name']}, {loc}".strip(", "), f"https://relisten.net/{slug}/{y}/{m}/{d}", []
    return None, "", []


def set_label(name: str) -> str:
    m = re.match(r"Set (\d)", name)
    return f"Set {ROMAN[int(m[1])]}" if m and int(m[1]) < len(ROMAN) else name


def plan(cfg, out=None) -> Path | None:
    tracks, _ = core.scan(cfg)
    shows = defaultdict(lambda: defaultdict(list))  # (band, date) -> folder -> tracks
    for t in tracks:
        if core.SHOW.search(t.tags["album"]):
            continue
        parts = folder_parts(t.path.parent.name)
        if parts:
            band = t.tags["albumartist"] or t.tags["artist"] or t.path.parent.parent.name
            shows[(band, parts[0])][t.path.parent].append(t)
    rows = []
    for n, ((band, date), folders) in enumerate(sorted(shows.items()), 1):
        core.status(cfg, "live plan", n, len(shows), f"{band} {date}")
        place, url, sets = venue(cfg, band, date)
        conf = "HIGH" if place else "MEDIUM"
        if not place:
            place = re.sub(r",?\s*USA$", "", folder_parts(next(iter(folders)).name)[2]).replace(";", ",").strip()
            url = "folder name"
        set_folders = {f: folder_parts(f.name)[1] for f in folders if folder_parts(f.name)[1]}
        sources = [[f for f in folders if f in set_folders]] if set_folders else []
        sources += [[f] for f in sorted(folders) if f not in set_folders]
        for k, members in enumerate(sources):
            album = f"{band} · {date}" + (f" · {place}" if place else "") + (f" (source {k + 1})" if k else "")
            pool = {}
            for d, (name, titles) in enumerate(sets, 1):
                for i, title in enumerate(titles, 1):
                    pool.setdefault(norm(title), []).append((d, i, set_label(name)))
            total = len(sets) if sets else max([set_folders.get(f) or 1 for f in members] or [1])
            for f in members:
                for t in folders[f]:
                    rows.append(_r(t, "album", album, conf, url))
                    rows.append(_r(t, "albumartist", band, conf, url))
                    rows.append(_r(t, "date", date, conf, url))
                    hit = pool.get(norm(t.tags["title"]))
                    if hit:
                        d, i, label = hit.pop(0)
                        rows += [_r(t, "discnumber", f"{d}/{total}", "HIGH", url + " setlist"),
                                 _r(t, "tracknumber", str(i), "HIGH", url + " setlist"),
                                 _r(t, "discsubtitle", label, "HIGH", url + " setlist")]
                    elif set_folders.get(f) and total > 1:
                        rows += [_r(t, "discnumber", f"{set_folders[f]}/{total}", "MEDIUM", "set folder name"),
                                 _r(t, "discsubtitle", f"Set {ROMAN[set_folders[f]]}", "MEDIUM", "set folder name")]
    if not rows:
        print("no dated live-show folders found")
        return None
    path = core.write_tsv(Path(out) if out else proposal_path(cfg, "live-names"), [r for r in rows if r["new"] != r["old"]])
    core.status(cfg, "live plan", finished=f"live plan: {len(shows)} shows proposed")
    print(f"{len(shows)} shows -> {path}\nReview it (playbooks/live-names.md), approve rows, then: tuneup live apply {path}")
    return path


def _r(t, field, new, conf, evidence):
    return {"path": t.rel, "field": field, "old": t.tags.get(field, ""), "new": new, "confidence": conf,
            "evidence": evidence, "note": "", "approve": ""}
