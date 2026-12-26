"""Embed each folder's cover.jpg into its MP3/FLAC files (front cover, max 1000 px).

Replaced pictures are saved by hash in the run's journal (art/ + art.tsv), so undo puts them back.
"""
from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path

from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError
from PIL import Image

from . import core
from .covers import album_folders

MAX = 1000


def cover_bytes(jpg: Path) -> bytes:
    im = Image.open(jpg)
    if max(im.size) <= MAX and im.format == "JPEG":
        return jpg.read_bytes()
    im = im.convert("RGB")
    im.thumbnail((MAX, MAX), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90, optimize=True)
    return buf.getvalue()


def pictures(p: Path) -> list[tuple]:
    """(data, mime, type, desc) of every embedded picture."""
    if p.suffix.lower() == ".flac":
        return [(x.data, x.mime, x.type, x.desc) for x in FLAC(p).pictures]
    try:
        return [(a.data, a.mime, a.type, a.desc) for a in ID3(p).getall("APIC")]
    except ID3NoHeaderError:
        return []


def set_pictures(p: Path, pics: list[tuple]) -> None:
    if p.suffix.lower() == ".flac":
        f = FLAC(p)
        f.clear_pictures()
        for data, mime, ptype, desc in pics:
            pic = Picture()
            pic.data, pic.mime, pic.type, pic.desc = data, mime, ptype, desc
            try:
                im = Image.open(io.BytesIO(data))
                pic.width, pic.height, pic.depth = im.width, im.height, 24
            except OSError:
                pass
            f.add_picture(pic)
        f.save()
        return
    try:
        tags = ID3(p, translate=False)
    except ID3NoHeaderError:
        tags = ID3()
    tags.delall("APIC")
    for data, mime, ptype, desc in pics:
        tags.add(APIC(encoding=3, mime=mime, type=ptype, desc=desc, data=data))
    tags.save(p, v2_version=4 if tags.version[1] == 4 else 3)  # mutagen loads v2.2 frames as v2.3 ones


def save_art(run: core.Run, p: Path, pics: list[tuple]) -> None:
    (run.dir / "art").mkdir(exist_ok=True)
    with open(run.dir / "art.tsv", "a", encoding="utf-8") as idx:
        if not pics:
            idx.write(f"{p}\t-\t\t\t\n")
        for data, mime, ptype, desc in pics:
            h = hashlib.sha1(data).hexdigest()
            blob = run.dir / "art" / h
            if not blob.exists():
                blob.write_bytes(data)
            idx.write(f"{p}\t{h}\t{mime}\t{int(ptype)}\t{base64.b64encode(desc.encode()).decode()}\n")


def restore_art(run: core.Run, journal_dir: Path) -> None:
    """Put back the pictures a run replaced (used by undo)."""
    saved: dict[str, list] = {}
    for line in core.read_lines(journal_dir / "art.tsv"):
        path, h, mime, ptype, desc = (line.split("\t") + [""] * 5)[:5]
        lst = saved.setdefault(path, [])
        if h != "-":
            lst.append(((journal_dir / "art" / h).read_bytes(), mime, int(ptype), base64.b64decode(desc).decode()))
    mp = core.load_manifest(run.cfg.work_dir)
    for path, pics in saved.items():
        p = core.resolve(path, mp)
        if p.exists():
            save_art(run, p, pictures(p))
            set_pictures(p, pics)


def embed(cfg, folders=None, dry_run=False) -> None:
    todo = [d for d in album_folders(cfg, folders) if (d / "cover.jpg").exists()]
    changed = same = 0
    with core.writer(cfg, "embed-covers", "embed-covers") as run:
        for n, d in enumerate(todo, 1):
            core.status(cfg, "embed covers", n, len(todo), core.rel_to(d, cfg.music_dir))
            img = cover_bytes(d / "cover.jpg")
            for p in sorted(d.iterdir()):
                if p.suffix.lower() not in (".mp3", ".flac"):
                    continue
                old = pictures(p)
                if len(old) == 1 and old[0][0] == img and old[0][2] == 3:
                    same += 1
                    continue
                changed += 1
                if not dry_run:
                    save_art(run, p, old)
                    set_pictures(p, [(img, "image/jpeg", 3, "")])
    core.status(cfg, "embed covers", finished=f"embedded covers: {changed} files")
    print(f"{'would change' if dry_run else 'changed'} {changed}, already right {same}")
