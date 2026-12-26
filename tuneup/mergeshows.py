"""Merge a show held twice into one album.

`plan` finds the same show in two folders (same band and date in live album names, e.g. a "(source 2)" or
"(2nd source)" copy) and folders holding both MP3 and FLAC of the same tracks. Tracks pair up only when their
durations agree within 1.5 s and the audio is proven the same: identical decoded audio, or Chromaprint
similarity above 0.85. Pairs whose titles differ need high confidence and are flagged for the human.
`apply` (approved rows only): the better copy stays (FLAC over lossy, then bitrate), takes the main copy's tags
(keeping its own ReplayGain) and file name; the other copy goes to staging. A second folder left with no audio
has its leftovers staged and is removed. Journaled; undo reverses it.
"""
from __future__ import annotations

import functools
import re
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

from . import core
from .lyrics import norm
from .proposals import APPROVED

FIELDS = ["main", "other", "keep", "similarity", "confidence", "evidence", "note", "approve"]
RG = {"replaygain_track_gain", "replaygain_track_peak", "replaygain_album_gain", "replaygain_album_peak"}
SOURCE = re.compile(r"\s*\((?:\d+(?:st|nd|rd|th) source|source \d+)\)$", re.I)


def raw_fp(path) -> list[int]:
    if not shutil.which("fpcalc"):
        return []
    out = subprocess.run(["fpcalc", "-raw", "-length", "90", str(path)], capture_output=True, text=True).stdout
    m = re.search(r"FINGERPRINT=(.*)", out)
    return [int(x) for x in m.group(1).split(",") if x] if m else []


def similarity(a: list[int], b: list[int]) -> float:
    """Share of equal bits between two raw Chromaprints, best over small time offsets."""
    if min(len(a), len(b)) < 20:
        return 0.0
    best = 0.0
    for off in range(-8, 9):
        pairs = [(a[i], b[i + off]) for i in range(max(0, -off), min(len(a), len(b) - off))]
        if pairs:
            bits = sum(bin((x ^ y) & 0xFFFFFFFF).count("1") for x, y in pairs)
            best = max(best, 1 - bits / (32 * len(pairs)))
    return best


def quality(t) -> tuple:
    return (t.path.suffix.lower() == ".flac", t.kbps)


def pair(cfg, main: list, other: list) -> list[dict]:
    rows, used = [], set()
    fp, md5 = functools.cache(lambda path: raw_fp(path)), functools.cache(lambda path: core.audio_md5(path))
    for a in main:
        best = None
        for b in other:
            if id(b) in used or abs(a.length - b.length) > 1.5:
                continue
            if not (md5(a.path) and md5(b.path)):
                continue  # damaged files prove nothing
            if md5(a.path) == md5(b.path):
                best = (b, 1.0, "identical decoded audio")
                break
            s = similarity(fp(a.path), fp(b.path))
            if s > 0.85 and (best is None or s > best[1]):
                best = (b, s, f"chromaprint {s:.3f}")
        if not best:
            continue
        b, s, ev = best
        same_title = norm(a.tags["title"]) == norm(b.tags["title"])
        conf = "HIGH" if s >= 0.95 else "MEDIUM"
        if not same_title and conf != "HIGH":
            print(f"refused (titles differ, similarity {s:.2f}): {a.rel} | {b.rel}")
            continue
        used.add(id(b))
        keep = b if quality(b) > quality(a) else a
        rows.append({"main": a.rel, "other": b.rel, "keep": keep.rel, "similarity": f"{s:.3f}", "confidence": conf,
                     "evidence": f"{ev}; durations {a.length:.1f}s / {b.length:.1f}s",
                     "note": "" if same_title else f"TITLES DIFFER: {a.tags['title']!r} vs {b.tags['title']!r}", "approve": ""})
    return rows


def groups(tracks):
    """-> [(main tracks, other tracks)] for shows held twice."""
    shows = defaultdict(lambda: defaultdict(list))
    for t in tracks:
        m = core.SHOW.search(t.tags["album"])
        if m:
            band = t.tags["albumartist"] or t.tags["artist"]
            shows[(band, m[1])][t.path.parent].append(t)
    out = []
    for folders in shows.values():
        dirs = sorted(folders, key=lambda d: (bool(SOURCE.search(folders[d][0].tags["album"])), -len(folders[d]), str(d)))
        out += [(folders[dirs[0]], folders[d]) for d in dirs[1:]]
        for d in dirs:  # MP3 and FLAC of the same tracks in one folder
            mp3 = [t for t in folders[d] if t.path.suffix.lower() != ".flac"]
            flac = [t for t in folders[d] if t.path.suffix.lower() == ".flac"]
            if mp3 and flac:
                out.append((mp3, flac))
    return out


def plan(cfg, out=None) -> Path | None:
    tracks, _ = core.scan(cfg)
    gs = groups(tracks)
    rows = []
    for n, (main, other) in enumerate(gs, 1):
        core.status(cfg, "merge-shows plan", n, len(gs), main[0].tags["album"])
        rows += pair(cfg, main, other)
    if not rows:
        print("no show is held twice (with proven same audio)")
        return None
    from .proposals import proposal_path
    path = core.write_tsv(Path(out) if out else proposal_path(cfg, "merge-shows"), rows, FIELDS)
    core.status(cfg, "merge-shows plan", finished=f"merge-shows plan: {len(rows)} track pairs in {len(gs)} shows")
    print(f"{len(rows)} track pairs -> {path}\nReview (playbooks/merge-shows.md), approve rows, then: tuneup merge-shows apply {path}")
    return path


def apply(cfg, tsv, replaygain=True) -> None:
    rows = [r for r in core.read_tsv(tsv) if r.get("approve", "").strip().lower() in APPROVED]
    if not rows:
        print("no approved rows: mark `approve` = y on the pairs to merge")
        return
    mp = core.load_manifest(cfg.work_dir)
    folders, merged = set(), 0
    with core.writer(cfg, "merge-shows", f"merge-shows apply {tsv}") as run:
        for r in rows:
            main, other, keep = (core.resolve(cfg.music_dir / r[k], mp) for k in ("main", "other", "keep"))
            if not (main.exists() and other.exists() and keep in (main, other)
                    and run.in_library(main) and run.in_library(other)):
                print(f"skip (files moved or missing): {r['main']}")
                continue
            if not (core.audio_md5(main) and core.audio_md5(other)):  # also guards plans written by older versions
                print(f"skip (damaged, does not decode to its full length): {r['main']} | {r['other']}")
                continue
            drop = other if keep == main else main
            if keep != main:
                tags = {k: v for k, v in core.snapshot(core.read(main)).items() if k not in RG}
                own_rg = {k: v for k, v in core.snapshot(core.read(keep)).items() if k in RG}
                t = core.read(keep)
                run.backup(keep)
                core.restore(t, {k: v for k, v in tags.items() if core.can_write(t, k)} | own_rg)
                run.writes += 1
            run.stage(drop, "merged-shows")
            if keep != main and keep != main.with_suffix(keep.suffix):
                run.move(keep, main.with_suffix(keep.suffix))
            folders.add(main.parent)
            if other.parent != main.parent:
                folders.add(other.parent)
            merged += 1
        for d in sorted(folders):
            if d.exists() and not any(core.is_audio(p) for p in d.rglob("*")) and d != cfg.music_dir:
                for p in sorted(d.rglob("*"), reverse=True):
                    if p.is_file():
                        run.stage(p, "merged-shows")
                core.prune([d] + [p for p in d.rglob("*") if p.is_dir()], cfg.music_dir)
    core.status(cfg, "merge-shows", finished=f"merge-shows: {merged} tracks merged")
    print(f"{merged} tracks merged; the other copies are in {cfg.staging_dir / 'merged-shows'}. Undo: tuneup undo {run.id}")
    kept = sorted(d for d in folders if d.exists())
    if kept and replaygain and shutil.which("rsgain"):  # album gain changed: its tracks changed
        from . import replaygain
        replaygain.run(cfg, kept)
