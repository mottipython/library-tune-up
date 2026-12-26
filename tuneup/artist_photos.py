"""artist.jpg in each artist folder that has none (Navidrome shows it on artist pages).

1. Deezer: only an exact name match (case, accents, '&'/'and' ignored); among same-name acts the best known one.
2. The MusicBrainz artist ID in the tags -> Wikidata image (P18) -> Wikimedia Commons, 1000 px wide.
Only creates files, journaled, so undo removes them. Never replaces an existing artist.* image.
"""
from __future__ import annotations

import io
import urllib.parse
from pathlib import Path

from PIL import Image

from . import core


def norm(s: str) -> str:
    return " ".join(core.fold(s).replace("&", "and").split())


def deezer(cfg, name: str):
    r = core.http(cfg, "https://api.deezer.com/search/artist?limit=10&q=" + urllib.parse.quote(name)) or {}
    hits = [a for a in r.get("data", []) if norm(a.get("name", "")) == norm(name)
            and a.get("picture_xl") and "/artist//" not in a["picture_xl"]]  # that path is Deezer's blank picture
    if hits:
        a = max(hits, key=lambda a: a.get("nb_fan", 0))
        return a["picture_xl"], f"https://www.deezer.com/artist/{a['id']}"
    return None


def mbid(folder: Path) -> str:
    for p in core.walk_audio(folder):
        t = core.read(p)
        v = core.text(t, "musicbrainz_albumartistid") or core.text(t, "musicbrainz_artistid")
        if v:
            return v.split("; ")[0].split("/")[0]
    return ""


def commons(cfg, artist_id: str):
    r = core.http(cfg, f"https://musicbrainz.org/ws/2/artist/{artist_id}?inc=url-rels&fmt=json") or {}
    wd = next((u["url"]["resource"].rsplit("/", 1)[-1] for u in r.get("relations", []) if u.get("type") == "wikidata"), None)
    if not wd:
        return None
    e = core.http(cfg, f"https://www.wikidata.org/wiki/Special:EntityData/{wd}.json") or {}
    claims = e.get("entities", {}).get(wd, {}).get("claims", {}).get("P18")
    if not claims:
        return None
    fn = claims[0]["mainsnak"]["datavalue"]["value"]
    return ("https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(fn) + "?width=1000",
            "https://commons.wikimedia.org/wiki/File:" + urllib.parse.quote(fn.replace(" ", "_")))


def is_image(data: bytes) -> bool:
    try:
        Image.open(io.BytesIO(data)).verify()
        return True
    except Exception:
        return False


def artist_dirs(cfg) -> list[Path]:
    skip = set(cfg.photo_skip)
    return sorted(d for d in cfg.music_dir.iterdir()
                  if d.is_dir() and not d.name.startswith(".") and d.name not in skip and not core.inside(d, cfg.staging_dir))


def run(cfg, dry_run=False) -> None:
    todo = [d for d in artist_dirs(cfg) if not any(d.glob("artist.*"))]
    found = 0
    with core.writer(cfg, "artist-photos", "artist-photos") as w, open(cfg.work_dir / "artist_photos.tsv", "a", encoding="utf-8") as log:
        for n, d in enumerate(todo, 1):
            core.status(cfg, "artist photos", n, len(todo), d.name)
            hit = deezer(cfg, cfg.photo_aliases.get(d.name, d.name))
            if not hit and cfg.musicbrainz_contact and (a := mbid(d)):
                hit = commons(cfg, a)
            print(f"{'found' if hit else 'none '}  {d.name}  {hit[1] if hit else ''}", flush=True)
            if not hit or dry_run:
                continue
            img = core.http(cfg, hit[0], raw=True)
            if img and len(img) > 5000 and is_image(img) and not any(d.glob("artist.*")):
                (d / "artist.jpg").write_bytes(img)
                w.created(d / "artist.jpg")
                log.write(f"{core.rel_to(d / 'artist.jpg', cfg.music_dir)}\t{hit[1]}\n")
                found += 1
    core.status(cfg, "artist photos", finished=f"artist photos: {found} of {len(todo)} artists")
    print(f"{found} artist photos saved. Undo: tuneup undo {w.id}")
