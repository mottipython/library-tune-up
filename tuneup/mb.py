"""MusicBrainz IDs + genres as proposals. Read-only lookups at 1 request/second; `mb apply` writes HIGH rows only."""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
import urllib.parse
from collections import defaultdict
from pathlib import Path

from . import core
from .audit import albums_of
from .proposals import proposal_path

API = "https://musicbrainz.org/ws/2/"
IDS = ["musicbrainz_trackid", "musicbrainz_releasetrackid", "musicbrainz_albumid", "musicbrainz_releasegroupid",
       "musicbrainz_artistid", "musicbrainz_albumartistid"]
JUNK_GENRE = {"", "other", "unknown", "misc", "none", "genre", "untitled"}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").lower().replace("’", "'")
    s = re.sub(r"\(.*?\)|\[.*?\]", "", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def sim(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


_cache: dict | None = None


def mb(cfg, path: str, **q):
    global _cache
    if _cache is None:
        f = cfg.work_dir / "mb_cache.json"
        _cache = json.loads(f.read_text()) if f.exists() else {}
    cache = _cache
    key = path + "?" + urllib.parse.urlencode(sorted(q.items()))
    if key not in cache:
        cache[key] = core.http(cfg, API + path + "?" + urllib.parse.urlencode(q | {"fmt": "json"}))
        if len(cache) % 20 == 0:
            save_cache(cfg)
    return cache[key]


def save_cache(cfg) -> None:
    if _cache is not None:
        (cfg.work_dir / "mb_cache.json").write_text(json.dumps(_cache))


def artist_lookup(cfg, name: str):
    d = mb(cfg, "artist", query=f'artist:"{name.replace(chr(34), "")}"', limit=5) or {}
    best = max(d.get("artists", []), key=lambda a: sim(a["name"], name) + (0.3 if a.get("score", 0) >= 95 else 0), default=None)
    return best if best and sim(best["name"], name) >= 0.95 else None


def genres(cfg, kind: str, mbid: str) -> list[str]:
    d = mb(cfg, f"{kind}/{mbid}", inc="genres") or {}
    return [g["name"].title() for g in sorted(d.get("genres", []), key=lambda g: -g["count"])[:3]]


def match(local: list, rel: dict):
    """-> ({path: (track, disc)}, share matched). By position when counts agree, else by title + duration."""
    flat = [(m["position"], t) for m in rel.get("media", []) for t in m.get("tracks", [])]
    ls = sorted(local, key=lambda t: (core.num(t.tags["discnumber"]) or 1, core.num(t.tags["tracknumber"])))
    close = lambda t, lt: abs((t.get("length") or 0) / 1000 - lt.length) <= 6
    if len(flat) == len(ls):
        res = {lt.path: (t, d) for lt, (d, t) in zip(ls, flat)}
        if sum(close(res[lt.path][0], lt) or sim(res[lt.path][0]["title"], lt.tags["title"]) > 0.8 for lt in ls) / len(ls) >= 0.7:
            return res, sum(close(res[lt.path][0], lt) for lt in ls) / len(ls)
    res, used = {}, set()
    for lt in ls:
        best = None
        for k, (d, t) in enumerate(flat):
            s = sim(t["title"], lt.tags["title"])
            if k not in used and (s >= 0.8 or (s >= 0.6 and close(t, lt))):
                if best is None or s + 0.3 * close(t, lt) > best[0]:
                    best = (s + 0.3 * close(t, lt), k, t, d)
        if best:
            used.add(best[1])
            res[lt.path] = (best[2], best[3])
    return res, len(res) / len(ls)


def find_release(cfg, artist: str, album: str, local: list):
    title = re.sub(r"\s*\((remaster(ed)?|deluxe edition|special edition|\d+ remaster.*?)\)", "", album, flags=re.I).strip()
    queries = [f'release:"{title}" AND artist:"{artist}"'] if artist and artist != "Various Artists" else []
    cands, seen = [], set()
    for q in queries + [f'release:"{title}"']:
        for r in (mb(cfg, "release", query=q.replace('""', ""), limit=15) or {}).get("releases", []):
            if r["id"] not in seen and sim(r["title"], title) >= 0.75:
                seen.add(r["id"])
                cands.append(r)
    cands.sort(key=lambda c: (c.get("track-count") != len(local), -sim(c["title"], title)))
    best = None
    for c in cands[:6]:
        rel = mb(cfg, f"release/{c['id']}", inc="recordings+release-groups+artist-credits")
        if not rel:
            continue
        res, q = match(local, rel)
        count = sum(len(m.get("tracks", [])) for m in rel.get("media", []))
        score = q + 0.15 * (count == len(local))
        if best is None or score > best[0]:
            best = (score, rel, res, q, count)
        if count == len(local) and q >= 0.95:
            break
    return best


def acoustid_lookup(cfg, path: Path) -> str:
    """'Artist - Title (score) URL' for the best AcoustID match, or ''. Sends only the fingerprint."""
    fp = core.fingerprint(path)
    if not fp or not cfg.acoustid_key:
        return ""
    data = urllib.parse.urlencode({"client": cfg.acoustid_key, "meta": "recordings", "duration": int(fp[0]),
                                   "fingerprint": fp[1]}).encode()
    d = core.http(cfg, "https://api.acoustid.org/v2/lookup", data=data) or {}
    for r in sorted(d.get("results", []), key=lambda r: -r.get("score", 0)):
        for rec in r.get("recordings", []):
            if rec.get("title"):
                artist = ", ".join(a["name"] for a in rec.get("artists", []))
                return f"{artist} - {rec['title']} ({r['score']:.2f}) https://musicbrainz.org/recording/{rec['id']}"
    return ""


def lookup(cfg, out=None) -> Path | None:
    tracks, _ = core.scan(cfg)
    albums = albums_of(tracks)
    rows = []
    stats = defaultdict(int)

    def add(t, field, new, conf, ev, note=""):
        if new and new != t.tags.get(field, ""):
            rows.append({"path": t.rel, "field": field, "old": t.tags.get(field, ""),
                         "new": new, "confidence": conf, "evidence": ev, "note": note, "approve": ""})

    for n, ((artist, album), local) in enumerate(albums.items(), 1):
        core.status(cfg, "mb lookup", n, len(albums), f"{artist} / {album}")
        if all(t.tags["musicbrainz_albumid"] for t in local) or not album:
            continue
        needs_genre = any(t.tags["genre"].lower() in JUNK_GENRE for t in local)
        if core.SHOW.search(album):  # live tapes: artist ID and genre only
            a = artist_lookup(cfg, artist)
            if a:
                g = "; ".join(genres(cfg, "artist", a["id"])) if needs_genre else ""
                for t in local:
                    add(t, "musicbrainz_artistid", a["id"], "HIGH", f"https://musicbrainz.org/artist/{a['id']}")
                    if t.tags["genre"].lower() in JUNK_GENRE:
                        add(t, "genre", g, "HIGH", f"https://musicbrainz.org/artist/{a['id']}", "artist genres")
            stats["live"] += 1
            continue
        best = find_release(cfg, artist, album, local)
        if not best:
            stats["none"] += 1
            continue
        _, rel, res, q, count = best
        conf = "HIGH" if q >= 0.85 and count == len(local) else "MEDIUM" if q >= 0.6 else "LOW"
        note = f'MB "{rel["title"]}": {len(res)}/{len(local)} matched, {count} tracks on the release'
        if conf != "HIGH" and cfg.acoustid_key:
            probe = sorted(local, key=lambda t: core.num(t.tags["tracknumber"]))[0]
            hit = acoustid_lookup(cfg, probe.path)
            rec = res.get(probe.path, ({}, 0))[0].get("recording", {}).get("id", "")
            if rec and rec in hit:
                conf = "HIGH" if count == len(local) else "MEDIUM"
                note += "; AcoustID confirms"
        stats[conf] += 1
        ev = f"https://musicbrainz.org/release/{rel['id']}"
        rg = rel.get("release-group", {}).get("id", "")
        credit = "; ".join(x["artist"]["id"] for x in rel.get("artist-credit") or [] if x.get("artist"))
        g = "; ".join(genres(cfg, "release-group", rg)) if rg and needs_genre else ""
        for t in local:
            add(t, "musicbrainz_albumid", rel["id"], conf, ev, note)
            add(t, "musicbrainz_releasegroupid", rg, conf, ev)
            add(t, "musicbrainz_albumartistid", credit, conf, ev)
            if t.path in res:
                tr, _ = res[t.path]
                add(t, "musicbrainz_trackid", tr["recording"]["id"], conf, ev)
                add(t, "musicbrainz_releasetrackid", tr["id"], conf, ev)
                tc = tr["recording"].get("artist-credit") or tr.get("artist-credit") or []
                add(t, "musicbrainz_artistid", "; ".join(x["artist"]["id"] for x in tc if x.get("artist")), conf, ev)
            if t.tags["genre"].lower() in JUNK_GENRE:
                add(t, "genre", g, conf, ev, "release-group genres")
    save_cache(cfg)
    core.status(cfg, "mb lookup", finished=f"mb lookup: {dict(stats)}")
    if not rows:
        print("nothing to propose")
        return None
    path = core.write_tsv(Path(out) if out else proposal_path(cfg, "mb-ids"), rows)
    print(f"{dict(stats)} -> {path}\nApply HIGH rows after approval: tuneup mb apply {path}")
    return path
