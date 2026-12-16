"""ReplayGain tags with rsgain, one album folder at a time. Tags are backed up first, so undo removes them."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import core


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
            r = subprocess.run(["rsgain", "custom", "-a", "-s", "i", *map(str, files)], capture_output=True, text=True)
            if r.returncode:
                failed += 1
                print(f"rsgain failed on {d}: {r.stderr.strip()[:200]}")
            w.writes += len(files)
    core.status(cfg, "replaygain", finished=f"replaygain: {len(dirs) - failed} albums")
    print(f"{len(dirs) - failed} albums tagged, {failed} failed. Undo: tuneup undo {w.id}")
