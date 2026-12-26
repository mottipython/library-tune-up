"""cover.jpg for every album folder.

`covers`         real art first (Cover Art Archive, phish.in), then an optional generated poster.
`covers prompts` one image-model prompt per live show without real art -> cover_prompts.md + slugs TSV.
`covers place`   crop the returned images square, add the band/date/venue text band, save cover.jpg.
"""
from __future__ import annotations

import calendar
import colorsys
import hashlib
import io
import math
import random
import re
import shutil
import subprocess
import urllib.parse
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import core
from .audit import COVER
from .live import show_date

DISC = re.compile(r"\s*[\(\[]?\s*(disc|cd|disk)[\s\-]*\d+\s*[\)\]]?|\s*\(\s*\d+\s*of\s*\d+\s*\)", re.I)
SLUG_FIELDS = ["folder", "slug", "line1", "line2", "line3"]
SEASONS = ["deep winter", "deep winter", "late winter", "early spring", "spring", "early summer", "high summer",
           "late summer", "early autumn", "autumn", "late autumn", "early winter"]


@cache
def _font_path(bold: bool) -> str | None:
    names = ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf"] if bold else \
            ["DejaVuSans-ExtraLight.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf", "arial.ttf"]
    for n in names:
        try:
            ImageFont.truetype(n, 10)
            return n
        except OSError:
            pass
    if shutil.which("fc-match"):
        r = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold" if bold else "sans"], capture_output=True, text=True)
        if r.stdout:
            return r.stdout
    return None


def font(size: int, bold=True):
    p = _font_path(bold)
    return ImageFont.truetype(p, size) if p else ImageFont.load_default(size)


def fit(draw, text, width, size, bold=True):
    while size > 14:
        f = font(size, bold)
        if draw.textlength(text, font=f) <= width:
            return f
        size -= 2
    return font(size, bold)


def first_tags(folder: Path):
    for f in sorted(folder.iterdir()):
        if core.is_audio(f):
            t = core.read(f)
            if t is not None:
                g = lambda k: core.text(t, k).split("; ")[0]
                return {"artist": g("albumartist") or g("artist"), "album": g("album"), "date": g("date")}
    return None


def poster_lines(folder: Path, tags: dict) -> tuple[str, str, str]:
    album, artist = tags["album"], tags["artist"] or folder.parent.name
    if core.SHOW.search(album):
        band, date, *rest = album.split(" · ")
        return band, date, " · ".join(rest)
    date = show_date(folder.name)
    if date:
        venue = folder.name[(m.end() if (m := re.search(re.escape(date[:4]) + r".{0,6}" + date[-2:], folder.name)) else 0):]
        return artist, date, venue.strip(" -_,·")
    return artist, DISC.sub("", album or folder.name).strip(" -_"), tags["date"][:4]


# ---------- real art ----------

def caa(cfg, rgid):
    return core.http(cfg, f"https://coverartarchive.org/release-group/{rgid}/front-500", raw=True)


def from_musicbrainz(cfg, artist, album):
    title = DISC.sub("", album).strip(" -_")
    if not title or title.lower() in ("unknown album", "live"):
        return None
    q = f'releasegroup:"{title}"' + (f' AND artist:"{artist}"' if artist else "")
    res = core.http(cfg, "https://musicbrainz.org/ws/2/release-group/?fmt=json&limit=5&query=" + urllib.parse.quote(q))
    for rg in (res or {}).get("release-groups", []):
        if rg.get("score", 0) >= 95 and re.sub(r"\W", "", rg["title"].lower()) == re.sub(r"\W", "", title.lower()):
            img = caa(cfg, rg["id"])
            if img:
                return img, f"Cover Art Archive: {rg['title']}"
    return None


def from_dated_release(cfg, artist, date):
    """Official live release with the show date in its title, e.g. 'Cornell 5/8/77'."""
    y, m, d = date.split("-")
    forms = [f"{int(m)}/{int(d)}/{y[2:]}", f"{int(m)}/{int(d)}/{y}", date]
    q = f'artist:"{artist}" AND (' + " OR ".join(f'"{f}"' for f in forms) + ")"
    res = core.http(cfg, "https://musicbrainz.org/ws/2/release-group/?fmt=json&limit=10&query=" + urllib.parse.quote(q))
    for rg in (res or {}).get("release-groups", []):
        if any(re.search(rf"(?<!\d){re.escape(f)}(?!\d)", rg["title"]) for f in forms):
            img = caa(cfg, rg["id"])
            if img:
                return img, f"Cover Art Archive: {rg['title']}"
    return None


def from_phishin(cfg, date):
    url = (core.http(cfg, f"https://phish.in/api/v2/shows/{date}") or {}).get("album_cover_url")
    img = core.http(cfg, url, raw=True) if url else None
    return (img, f"phish.in {date}") if img else None


def generate(lines: tuple[str, str, str], seed: str) -> bytes:
    """Concert-poster style fallback: rings and rays seeded by the album, text block below."""
    S = 1000
    rnd = random.Random(hashlib.md5(seed.encode()).hexdigest())
    h = rnd.random()
    col = lambda dh, s, v: tuple(int(x * 255) for x in colorsys.hsv_to_rgb((h + dh) % 1, s, v))
    bg, a, b, c = col(0, .55, .22), col(.08, .75, .85), col(.5, .6, .95), col(.33, .5, .7)
    img = Image.new("RGB", (S, S), bg)
    d = ImageDraw.Draw(img)
    cx, cy = S / 2, S * .38
    for i in range(rnd.randint(14, 22), 0, -1):
        r = i * rnd.uniform(18, 26)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(a, b, c)[i % 3], width=rnd.randint(4, 12))
    rays = rnd.randint(12, 36)
    for i in range(rays):
        t = 2 * math.pi * i / rays
        d.line([cx, cy, cx + math.cos(t) * S, cy + math.sin(t) * S], fill=(a, b, c)[i % 3], width=2)
    img = img.filter(ImageFilter.GaussianBlur(1.2))
    d = ImageDraw.Draw(img)
    d.rectangle([0, S * .66, S, S], fill=bg)
    d.line([60, S * .66, S - 60, S * .66], fill=a, width=4)
    text_band(d, S, lines, S * .69, ((245, 240, 225), b, (220, 215, 200)), stroke=0)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


def text_band(d, S, lines, y, fills, stroke=2):
    big, mid, small = lines
    for text, size, bold, fill in ((big.upper(), 100, True, fills[0]), (mid, 64, False, fills[1]), (small, 44, False, fills[2])):
        if text:
            f = fit(d, text, S - 110, size, bold)
            d.text((S / 2, y), text, font=f, fill=fill, anchor="ma", stroke_width=stroke, stroke_fill=(0, 0, 0))
            y += f.size + 16


def album_folders(cfg, only=None):
    dirs = [Path(x) for x in only] if only else core.album_dirs(cfg)
    return [d for d in dirs if d.is_dir()]


def has_cover(d: Path) -> bool:
    return any(COVER.match(f.name) for f in d.iterdir())


def fetch(cfg, folders=None, generate_posters=True, dry_run=False) -> None:
    todo = [d for d in album_folders(cfg, folders) if not has_cover(d)]
    gen_log = cfg.work_dir / "covers_generated.tsv"
    found = made = 0
    with core.writer(cfg, "covers", "covers") as run:
        for n, d in enumerate(todo, 1):
            core.status(cfg, "covers", n, len(todo), core.rel_to(d, cfg.music_dir))
            tags = first_tags(d)
            if tags is None:
                continue
            artist = tags["artist"] or d.parent.name
            date = show_date(d.name) or (core.SHOW.search(tags["album"]) or [None, None])[1]
            got = None
            if cfg.musicbrainz_contact:
                got = from_dated_release(cfg, artist, date) if date else from_musicbrainz(cfg, artist, tags["album"] or d.name)
            if not got and date and re.sub(r"\W", "", artist.lower()) == "phish":
                got = from_phishin(cfg, date)
            art = None
            if got:
                try:
                    art = Image.open(io.BytesIO(got[0])).convert("RGB")
                except Exception:  # Pillow raises more than OSError, e.g. DecompressionBombError
                    print(f"not an image, ignored: {got[1]}")
                    got = None
            if got:
                found += 1
            elif generate_posters:
                got = generate(poster_lines(d, tags), artist + d.name), "generated poster"
                art = Image.open(io.BytesIO(got[0]))
                made += 1
            print(f"{(got[1] if got else 'none')[:40]:40}  {core.rel_to(d, cfg.music_dir)}", flush=True)
            if got and not dry_run:
                art.save(d / "cover.jpg", "JPEG", quality=92)
                run.created(d / "cover.jpg")
                if got[1] == "generated poster":
                    with open(gen_log, "a", encoding="utf-8") as f:
                        f.write(core.rel_to(d, cfg.music_dir) + "\n")
    core.status(cfg, "covers", finished=f"covers: {found} real, {made} generated")
    print(f"real covers {found}, generated {made}")


def slug(lines) -> str:
    return re.sub(r"[^a-z0-9]+", "-", " ".join(x for x in lines if x).lower()).strip("-")[:90] or "cover"


def highlights(d: Path, k=5) -> list[str]:
    """The longest tracks of the show: usually the jams people remember."""
    ts = []
    for f in sorted(d.iterdir()):
        if core.is_audio(f) and (t := core.read(f)) is not None:
            ts.append((getattr(t.info, "length", 0), core.text(t, "title").split("; ")[0]))
    return [title for _, title in sorted(ts, reverse=True)[:k] if title]


def prompts(cfg, folders=None, out=None) -> Path:
    generated = set(core.read_lines(cfg.work_dir / "covers_generated.tsv"))
    shows = {}
    for d in album_folders(cfg, folders):
        rel = core.rel_to(d, cfg.music_dir)
        tags = first_tags(d)
        if tags is None or (has_cover(d) and rel not in generated):
            continue
        lines = poster_lines(d, tags)
        if not show_date(lines[1] or "") and not core.SHOW.search(tags["album"]):
            continue
        shows.setdefault(slug(lines), []).append((rel, d, lines))
    out = Path(out or cfg.work_dir / "cover_prompts.md")
    md = [PROMPT_HEADER, ""]
    rows = []
    for i, (key, members) in enumerate(sorted(shows.items()), 1):
        rel, d, (band, date, place) = members[0]
        y, m, _ = (date.split("-") + ["", "", ""])[:3]
        mood = f"{SEASONS[int(m) - 1]} {y}" if m.isdigit() and 1 <= int(m) <= 12 else y
        venue, _, city = place.partition(", ")
        hl = highlights(d)
        md += [f"### {i}. `{key}.png`",
               f"- For: {band} · {date} · {place}",
               f"- Facts: {band}, {calendar.month_name[int(m)] if m.isdigit() and 1 <= int(m) <= 12 else ''} {y}, "
               f"{venue or 'venue unknown'}{', ' + city if city else ''}; season: {mood}"
               + (f"; long jams: {', '.join(hl)}" if hl else ""),
               f"- Paint: {venue or 'The venue'}{' in ' + city if city else ''} in {mood}: the building or the room as it "
               f"looked then, the weather and light of that season, a crowd of the era; one visual nod to "
               f"{hl[0] if hl else 'the music'}. (Agent: replace this line with a specific scene, see playbooks/covers.md.)",
               ""]
        rows += [{"folder": r, "slug": key, "line1": band, "line2": date, "line3": place} for r, _, _ in members]
    out.write_text("\n".join(md), encoding="utf-8")
    core.write_tsv(out.with_suffix(".slugs.tsv"), rows, SLUG_FIELDS)
    print(f"{len(shows)} shows -> {out}\nslugs: {out.with_suffix('.slugs.tsv')}")
    return out


def place(cfg, slugs_file, image_dir, dry_run=False) -> None:
    image_dir = Path(image_dir)
    rows = core.read_tsv(slugs_file)
    placed = 0
    with core.writer(cfg, "covers-place", f"covers place {slugs_file}") as run:
        for r in rows:
            d = core.library_path(cfg, cfg.music_dir / r["folder"])
            if not core.inside(d, cfg.music_dir):
                print(f"skip (outside music_dir): {r['folder']}")
                continue
            art = next((p for p in (image_dir / f"{r['slug']}{e}" for e in (".png", ".jpg", ".jpeg", ".webp")) if p.exists()), None)
            if not art or not d.is_dir():
                print(f"missing    {r['slug'] if not art else r['folder']}")
                continue
            if dry_run:
                print(f"would place {r['folder']}")
                continue
            S = 1000
            img = ImageOps.fit(Image.open(art).convert("RGB"), (S, S), Image.LANCZOS)
            shade = Image.new("L", (S, S), 0)
            ImageDraw.Draw(shade).rectangle([0, int(S * .64), S, S], fill=200)
            img = Image.composite(Image.new("RGB", (S, S), (10, 8, 14)), img, shade.filter(ImageFilter.GaussianBlur(40)))
            text_band(ImageDraw.Draw(img), S, (r["line1"], r["line2"], r["line3"]), S * .70,
                      ((245, 240, 225), (255, 214, 140), (225, 220, 205)))
            if (d / "cover.jpg").exists():
                run.stage(d / "cover.jpg", "replaced-covers")
            img.save(d / "cover.jpg", "JPEG", quality=92)
            run.created(d / "cover.jpg")
            placed += 1
            print(f"placed     {r['folder']}")
    core.status(cfg, "covers place", finished=f"covers place: {placed} show covers")


PROMPT_HEADER = """# Cover art for live shows: one image per entry

Make each image below and save it as a PNG named exactly as given (that name is how it finds its album).
Then: `tuneup covers place cover_prompts.slugs.tsv <folder with the images>`.

## Rules for every image
- Square, 1:1, at least 1024x1024.
- NO text, letters, numbers, signatures or logos with words. The band, date and venue are added afterwards.
- Keep the bottom third simpler and darker (the text band goes there); the subject sits in the top two thirds.
- Style: hand-painted concert-poster art, rich colour, strong shapes, a little grain; like a real record sleeve.
- Each image fits its own show (place, season, era, the band's feel). No two should look alike.
- Describe band motifs in words only; do not copy logos or trademarked artwork.

## Images
"""

