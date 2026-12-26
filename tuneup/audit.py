"""Health report: what makes the library look messy in a music server. Read-only."""
from __future__ import annotations

import json
import re
import time
from collections import Counter, defaultdict

from . import core

COVER = re.compile(r"^(cover|folder|front)\.(jpe?g|png|webp)$", re.I)
JUNK_TITLE = re.compile(r"^\d+\s*[-.]|\.(mp3|flac|m4a|ogg)$|_|^track\s*\d+$", re.I)
JUNK_ALBUM = re.compile(r"\b(disc|cd)\s*\d|\(\d+\s*kbps\)|\.(mp3|flac)\b|_", re.I)
UNKNOWN = re.compile(r"^(unknown.*|untitled|)$", re.I)


def norm_name(s: str) -> str:
    s = re.sub(r"^the\s+|\s*(&|and)\s*", " ", core.fold(s))
    return core.words(s).replace(" ", "")


def albums_of(tracks):
    albums = defaultdict(list)
    for t in tracks:
        albums[(t.tags["albumartist"] or t.tags["artist"], t.tags["album"])].append(t)
    return albums


def findings(cfg, tracks, unreadable) -> dict:
    F = defaultdict(set)
    albums = albums_of(tracks)
    by_name = defaultdict(set)
    for aa, al in albums:
        by_name[al].add(aa)
    for al, aas in by_name.items():
        if al and len(aas) > 1:
            F["album split across album artists (compilation?)"].add(f"{al}  <-  {sorted(aas)}")
    spellings = defaultdict(set)
    for t in tracks:
        for k in ("artist", "albumartist"):
            if t.tags[k]:
                spellings[norm_name(t.tags[k])].add(t.tags[k])
    for v in spellings.values():
        if len(v) > 1:
            F["same artist spelled differently"].add(" | ".join(sorted(v)))
    for (aa, al), ts in albums.items():
        name = f"{aa} / {al}"
        if UNKNOWN.match(al) or UNKNOWN.match(aa):
            F["unknown / empty artist or album"].add(f"{name}  ({len(ts)} tracks)")
        if JUNK_ALBUM.search(al):
            F["album title has junk (disc no., bitrate, underscores)"].add(name)
        if aa and aa == aa.lower() and aa != aa.upper():
            F["artist all lowercase"].add(aa)
        nums = Counter((core.num(t.tags["discnumber"]) or 1, core.num(t.tags["tracknumber"])) for t in ts)
        dup = [k for k, c in nums.items() if c > 1 and k[1]]
        if dup:
            F["duplicate track numbers in one album"].add(f"{name}  disc/track {sorted(dup)[:4]}")
        if any(not core.num(t.tags["tracknumber"]) for t in ts):
            F["tracks with no track number"].add(name)
        if not any(t.tags["date"] for t in ts):
            F["album with no year"].add(name)
        if len({t.path.parent for t in ts}) > 1:
            F["one album spread over several folders"].add(f"{name}  <- {len({t.path.parent for t in ts})} folders")
    for t in tracks:
        if not t.tags["title"] or JUNK_TITLE.search(t.tags["title"]):
            F["title missing or junk (numbers, extension, underscores)"].add(f"{t.rel}  title={t.tags['title']!r}")
        if t.path.suffix.lower() == ".mp3" and 0 < t.kbps < cfg.quality_floor_kbps:
            F[f"below the quality floor ({cfg.quality_floor_kbps} kbps)"].add(t.rel)
    for d in {t.path.parent for t in tracks}:
        if not any(COVER.match(f.name) for f in d.iterdir()):
            F["album folder without a cover image"].add(core.rel_to(d, cfg.music_dir))
    if unreadable:
        F["unreadable files"] = set(unreadable)
    return {k: sorted(v) for k, v in F.items()}


def run(cfg, quiet=False) -> dict:
    if not cfg.music_dir.is_dir():
        raise core.TuneupError(f"music_dir {cfg.music_dir} does not exist (drive not mounted?)")
    tracks, bad = core.scan(cfg)
    F = findings(cfg, tracks, bad)
    report = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "tracks": len(tracks),
              "albums": len(albums_of(tracks)), "findings": F}
    cfg.work_dir.mkdir(parents=True, exist_ok=True)
    (cfg.work_dir / "audit.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(cfg.work_dir / "audit_history.tsv", "a", encoding="utf-8") as h:
        h.write(f"{report['time']}\ttracks\t{len(tracks)}\n")
        h.writelines(f"{report['time']}\t{k}\t{len(v)}\n" for k, v in F.items())
    core.status(cfg, "audit", finished=f"audit {report['time'][:10]}: {len(tracks)} tracks, "
                f"{sum(len(v) for v in F.values())} findings")
    if not quiet:
        print(f"{len(tracks)} tracks, {report['albums']} albums  (full report: {cfg.work_dir / 'audit.json'})\n")
        for k, v in sorted(F.items(), key=lambda kv: -len(kv[1])):
            print(f"== {k}: {len(v)}")
            for x in v[:5]:
                print("   ", x[:150])
    return report


def baseline_path(cfg):
    return cfg.work_dir / "audit_baseline.json"


def counts(cfg, report) -> dict:
    return {"audio": core.count_audio(cfg.music_dir, [cfg.staging_dir]),
            "findings": {k: len(v) for k, v in report["findings"].items()}}


def accept(cfg) -> dict:
    """Take the current state as normal: later checks alert only when things get worse than this."""
    base = counts(cfg, run(cfg, quiet=True))
    baseline_path(cfg).write_text(json.dumps(base, indent=1), encoding="utf-8")
    print(f"baseline accepted: {base['audio']} audio files, " + ", ".join(f"{k}: {v}" for k, v in base["findings"].items()))
    return base


def check(cfg) -> int:
    """1 (and the reasons) if any problem count grew past the baseline or audio files disappeared."""
    if not baseline_path(cfg).exists():
        accept(cfg)
        return 0
    base = json.loads(baseline_path(cfg).read_text(encoding="utf-8"))
    now = counts(cfg, run(cfg, quiet=True))
    worse = [f"{k}: {base['findings'].get(k, 0)} -> {v}" for k, v in now["findings"].items() if v > base["findings"].get(k, 0)]
    if now["audio"] < base["audio"]:
        worse.append(f"audio files: {base['audio']} -> {now['audio']}")
    with open(cfg.work_dir / "audit_check.log", "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%F %T')}\t{'; '.join(worse) or 'clean'}\t{now['audio']}\n")
    print("; ".join(worse) if worse else f"clean ({now['audio']} audio files)")
    return 1 if worse else 0
