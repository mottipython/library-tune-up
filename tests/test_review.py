import shutil
import subprocess
from pathlib import Path

import mutagen
import pytest

from tuneup import core
from conftest import needs_ffmpeg, put


@needs_ffmpeg
@pytest.mark.parametrize("ext", ["flac", "mp3"])
def test_truncated_download_is_not_ok(tmp_path, ext):
    from tuneup import soulseek
    from tuneup.config import Config
    full, cut = tmp_path / f"full.{ext}", tmp_path / f"cut.{ext}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=30:a=0.3", str(full)], check=True)
    cut.write_bytes(full.read_bytes()[: full.stat().st_size * 6 // 10])
    cfg = Config(music_dir=tmp_path, work_dir=tmp_path / "w", staging_dir=tmp_path / "s")
    assert soulseek.verdict(cfg, full, cut, False)["verdict"] == "mismatch"


@pytest.mark.skipif(not shutil.which("rsgain"), reason="rsgain not installed")
def test_replaygain_undo_restores_mp3_and_m4a(lib, tones):
    from tuneup import journal, replaygain
    d = lib.music_dir / "rg"
    d.mkdir()
    shutil.copy(tones["a"], d / "1.mp3")
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(tones["a"]), "-c:a", "aac", str(d / "2.m4a")], check=True)
    gain = lambda: sorted(k for p in d.iterdir() for k in mutagen.File(p).tags.keys() if "replaygain" in k.lower())
    replaygain.run(lib, [d])
    assert gain()
    journal.undo(lib, last=True, yes=True)
    assert gain() == []
