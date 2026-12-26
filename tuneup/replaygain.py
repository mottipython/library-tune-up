"""ReplayGain tags with rsgain, one album folder at a time. Tags are backed up first, so undo removes them."""
from __future__ import annotations

import base64
import json
import shutil
import subprocess
from pathlib import Path

from mutagen.easymp4 import EasyMP4
from mutagen.id3 import ID3, RVA2, TXXX, ID3NoHeaderError
from mutagen.mp4 import MP4, MP4FreeForm

from . import core


def gain_tags(p: Path):
    """-> (tag object, its ReplayGain keys). The easy tag backup does not see these in MP3 and M4A."""
    if p.suffix.lower() == ".mp3":
        try:
            tags = ID3(p, translate=False)
        except ID3NoHeaderError:
            tags = ID3()
        return tags, [k for k in tags.keys() if k.startswith("RVA2:") or
                      k.lower().startswith(("txxx:replaygain_", "txxx:r128_"))]
    f = MP4(p)
    if f.tags is None:
        f.add_tags()
    return f, [k for k in f.tags.keys() if k.startswith("----:") and "replaygain_" in k.lower()]


def backup_gain(run: core.Run, p: Path) -> None:
    t = core.read(p)
    if t is None:
        return  # rsgain cannot write what cannot be read
    if p.suffix.lower() == ".mp3":
        tags, keys = gain_tags(p)
        old = [["rva2", f.desc, int(f.channel), f.gain, f.peak] if isinstance(f, RVA2) else
               ["txxx", f.desc, int(f.encoding), list(f.text)] for f in (tags[k] for k in keys)]
    elif isinstance(t, EasyMP4):  # not by extension: an MP3 named .m4a would stop the whole run
        f, keys = gain_tags(p)
        old = [["mp4", k, [base64.b64encode(bytes(v)).decode() for v in f.tags[k]]] for k in keys]
    else:
        return
    with open(run.dir / "gain.jsonl", "a", encoding="utf-8") as idx:
        idx.write(json.dumps({"path": str(p), "old": old}) + "\n")


def restore_gain(run: core.Run, journal_dir: Path) -> None:
    mp = core.load_manifest(run.cfg.work_dir)
    for rec in map(json.loads, core.read_lines(journal_dir / "gain.jsonl")):
        p = core.resolve(rec["path"], mp)
        if not p.exists():
            continue
        backup_gain(run, p)
        obj, keys = gain_tags(p)
        tags = obj if p.suffix.lower() == ".mp3" else obj.tags
        for k in keys:
            del tags[k]
        for kind, name, *v in rec["old"]:
            if kind == "rva2":
                tags.add(RVA2(desc=name, channel=v[0], gain=v[1], peak=v[2]))
            elif kind == "txxx":
                tags.add(TXXX(encoding=v[0], desc=name, text=v[1]))
            else:
                tags[name] = [MP4FreeForm(base64.b64decode(x)) for x in v[0]]
        if p.suffix.lower() == ".mp3":
            tags.save(p, v2_version=3 if tags.version[1] == 3 else 4)
        else:
            obj.save()


def run(cfg, folders=None) -> None:
    if not shutil.which("rsgain"):
        raise core.TuneupError("rsgain not found: see `tuneup doctor`")
    dirs = [Path(x) for x in folders] if folders else core.album_dirs(cfg)
    failed = 0
    with core.writer(cfg, "replaygain", "replaygain") as w:
        for n, d in enumerate(dirs, 1):
            core.status(cfg, "replaygain", n, len(dirs), core.rel_to(d, cfg.music_dir))
            files = [p for p in sorted(d.iterdir()) if core.is_audio(p)]
            for p in files:
                w.backup(p)
                backup_gain(w, p)
            r = subprocess.run(["rsgain", "custom", "-a", "-s", "i", *map(str, files)], capture_output=True, text=True)
            if r.returncode:
                failed += 1
                print(f"rsgain failed on {d}: {r.stderr.strip()[:200]}")
            w.writes += len(files)
    core.status(cfg, "replaygain", finished=f"replaygain: {len(dirs) - failed} albums")
    print(f"{len(dirs) - failed} albums tagged, {failed} failed. Undo: tuneup undo {w.id}")
    if failed:
        raise core.TuneupError(f"rsgain failed on {failed} albums")
