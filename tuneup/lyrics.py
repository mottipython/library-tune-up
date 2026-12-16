"""Synced lyrics from LRCLIB as .lrc sidecars. Never overwrites; live shows are skipped. Resumable via lyrics_log.tsv."""
from __future__ import annotations

import urllib.parse

from . import core

API = "https://lrclib.net/api/"


def find(cfg, artist, title, album, length):
    q = {"artist_name": artist, "track_name": title, "album_name": album, "duration": int(round(length))}
    d = core.http(cfg, API + "get?" + urllib.parse.urlencode(q))
    ok = lambda x: x and abs((x.get("duration") or 0) - length) <= 3
    if ok(d):
        return d
    hits = core.http(cfg, API + "search?" + urllib.parse.urlencode({"artist_name": artist, "track_name": title})) or []
    first = artist.lower().split(" ")[0]
    hits = [x for x in hits if ok(x) and first in (x.get("artistName") or "").lower()]
    hits.sort(key=lambda x: (not x.get("syncedLyrics"), abs(x["duration"] - length)))
    return hits[0] if hits else None


def run(cfg, folders=None, plain=False) -> None:
    log_file = cfg.work_dir / "lyrics_log.tsv"
    done = {line.split("\t")[0] for line in core.read_lines(log_file)}
    tracks, _ = core.scan(cfg, folders)
    tracks = [t for t in tracks if t.rel not in done]
    got = 0
    with core.writer(cfg, "lyrics", "lyrics") as w, open(log_file, "a", encoding="utf-8") as log:
        for n, t in enumerate(tracks, 1):
            if n % 20 == 0:
                core.status(cfg, "lyrics", n, len(tracks), t.rel)
            lrc = t.path.with_suffix(".lrc")
            if core.SHOW.search(t.tags["album"]):
                result = "skipped-live"
            elif lrc.exists():
                result = "exists"
            elif not (t.tags["artist"] and t.tags["title"]):
                result = "no-tags"
            else:
                d = find(cfg, t.tags["artist"].split("; ")[0], t.tags["title"], t.tags["album"], t.length)
                text = (d or {}).get("syncedLyrics") or ((d or {}).get("plainLyrics") if plain else None)
                if text:
                    with open(lrc, "x", encoding="utf-8") as f:
                        f.write(text)
                    w.created(lrc)
                    got += 1
                    result = "synced" if d.get("syncedLyrics") else "plain"
                else:
                    result = "instrumental" if (d or {}).get("instrumental") else "notfound"
            log.write(f"{t.rel}\t{result}\n")
            log.flush()
    core.status(cfg, "lyrics", finished=f"lyrics: {got} new .lrc files")
    print(f"{got} lyrics written. Undo: tuneup undo {w.id}")
