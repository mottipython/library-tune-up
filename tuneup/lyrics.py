"""Lyrics from LRCLIB as sidecars: synced -> .lrc (only when the duration agrees within 3 s), else plain -> .txt.

Live-show albums get plain lyrics only (the studio timing never fits a live take), matched on the exact
normalised artist and title. Jams, drums, tuning and the like are skipped, as are configured artists.
Never overwrites; each new file is journaled, so undo removes it. Resumable via lyrics_log.tsv.
"""
from __future__ import annotations

import re
import urllib.parse

from . import core

API = "https://lrclib.net/api/"


def norm(s: str) -> str:
    s = core.fold(s).replace("&", "and")
    return core.words(re.sub(r"\s*[\(\[].*?[\)\]]", "", s) or s)


def find(cfg, artist, title, album, length, live):
    """-> (kind, text) with kind 'synced', 'plain', 'instrumental' or 'notfound'."""
    if not live:
        d = core.http(cfg, API + "get?" + urllib.parse.urlencode(
            {"artist_name": artist, "track_name": title, "album_name": album, "duration": int(round(length))}))
        if d and abs((d.get("duration") or 0) - length) <= 3:
            if d.get("syncedLyrics"):
                return "synced", d["syncedLyrics"]
            if d.get("instrumental"):
                return "instrumental", ""
            if d.get("plainLyrics"):
                return "plain", d["plainLyrics"]
    hits = core.http(cfg, API + "search?" + urllib.parse.urlencode({"artist_name": artist, "track_name": title}))
    if hits is None:
        return "error", ""
    hits = [h for h in hits if norm(h.get("trackName")) == norm(title) and norm(h.get("artistName")) == norm(artist)]
    if not live:
        synced = [h for h in hits if h.get("syncedLyrics") and abs((h.get("duration") or 0) - length) <= 3]
        if synced:
            return "synced", min(synced, key=lambda h: abs(h["duration"] - length))["syncedLyrics"]
    if any(h.get("instrumental") for h in hits):
        return "instrumental", ""
    plain = [h for h in hits if h.get("plainLyrics")]
    return ("plain", plain[0]["plainLyrics"]) if plain else ("notfound", "")


def run(cfg, folders=None, synced_only=False) -> None:
    log_file = cfg.work_dir / "lyrics_log.tsv"
    done = {line.split("\t")[0] for line in core.read_lines(log_file)}
    skip_title = re.compile(cfg.lyrics_skip_titles, re.I)
    skip_artist = {norm(a) for a in cfg.lyrics_skip_artists}
    tracks, _ = core.scan(cfg, folders)
    tracks = [t for t in tracks if t.rel not in done]
    got, failed = {"synced": 0, "plain": 0}, 0
    with core.writer(cfg, "lyrics", "lyrics") as w, open(log_file, "a", encoding="utf-8") as log:
        for n, t in enumerate(tracks, 1):
            if n % 20 == 0:
                core.status(cfg, "lyrics", n, len(tracks), t.rel)
            artist, title = t.tags["artist"].split("; ")[0], t.tags["title"]
            live = bool(core.SHOW.search(t.tags["album"]))
            if t.path.with_suffix(".lrc").exists() or t.path.with_suffix(".txt").exists():
                result = "exists"
            elif not (artist and title):
                result = "no-tags"
            elif norm(artist) in skip_artist or norm(t.tags["albumartist"]) in skip_artist or skip_title.search(title):
                result = "skipped"
            else:
                result, text = find(cfg, artist, title, t.tags["album"], t.length, live)
                if result == "error":
                    failed += 1
                    continue
                if result == "plain" and synced_only:
                    result = "plain-not-wanted"
                if result in got:
                    out = t.path.with_suffix(".lrc" if result == "synced" else ".txt")
                    with open(out, "x", encoding="utf-8") as f:
                        f.write(text.strip() + "\n")
                    w.created(out)
                    got[result] += 1
            log.write(f"{t.rel}\t{result}{'-live' if live else ''}\n")
            log.flush()
    core.status(cfg, "lyrics", finished=f"lyrics: {got['synced']} synced, {got['plain']} plain")
    print(f"{got['synced']} synced (.lrc), {got['plain']} plain (.txt). Undo: tuneup undo {w.id}")
    if failed:
        raise core.TuneupError(f"{failed} lookups failed; run `tuneup lyrics` again to retry them")
