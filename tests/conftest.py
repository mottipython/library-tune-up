import shutil
import subprocess
from pathlib import Path

import mutagen
import pytest

from tuneup import core
from tuneup.config import Config

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@pytest.fixture(scope="session")
def tones(tmp_path_factory):
    """A few short sine-wave files, made once and copied into each test library."""
    d = tmp_path_factory.mktemp("tones")
    out = {}
    for name, freq, secs, ext, args in [("a", 440, 3, "mp3", ["-b:a", "128k"]), ("b", 550, 4, "mp3", ["-b:a", "128k"]),
                                        ("c", 660, 5, "mp3", ["-b:a", "320k"]), ("d", 770, 3, "flac", [])]:
        p = d / f"{name}.{ext}"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={secs}", *args, str(p)],
                       check=True)
        out[name] = p
    song = "aevalsrc=0.5*sin(2*PI*t*(300+200*sin(1.3*t)))+0.3*sin(2*PI*t*(900+300*sin(0.7*t))):d=25"
    for name, args in [("song.mp3", ["-b:a", "128k"]), ("song.flac", [])]:  # same music, two encodings
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", song, *args, str(d / name)], check=True)
        out[name] = d / name
    return out


@pytest.fixture
def any_recording(monkeypatch):
    """Lets `soulseek swap` take the short test tones, which are not the same recording."""
    from tuneup import soulseek
    monkeypatch.setattr(soulseek, "same_recording", lambda old, new: (1.0, ""))


def put(tones, root: Path, rel: str, tone: str, **tags) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(tones[tone], p)
    f = mutagen.File(p, easy=True)
    if f.tags is None:
        f.add_tags()
    for k, v in tags.items():
        f[k] = v
    f.save()
    return p


@pytest.fixture
def lib(tmp_path, tones):
    """A small messy library: lowercase artist, junk titles, a dated live tape, an identical second copy."""
    music = tmp_path / "Music"
    put(tones, music, "the band/greatest/track_01.mp3", "a", artist="the band", album="Greatest", title="track_01",
        tracknumber="1")
    put(tones, music, "the band/greatest/02 song two.mp3", "b", artist="the band", album="Greatest", title="Song Two",
        tracknumber="2", date="1999")
    put(tones, music, "Other Artist/Some Album/01 - Opening.flac", "d", artist="Other Artist", album="Some Album",
        title="Opening", tracknumber="1", date="2004")
    put(tones, music, "Other Artist/Some Album/02 - Closing.mp3", "c", artist="Other Artist", album="Some Album",
        title="Closing", tracknumber="2", date="2004")
    put(tones, music, "Other Artist/Some Album/02 - Closing (2).mp3", "c", artist="Other Artist", album="Some Album",
        title="Closing", tracknumber="2", date="2004")
    put(tones, music, "Jam Band/1997-11-22 Hampton/01 Intro.mp3", "a", artist="Jam Band", album="Hampton 97", title="Intro",
        tracknumber="1")
    put(tones, music, "Jam Band/1997-11-22 Hampton/02 Jam.mp3", "b", artist="Jam Band", album="Hampton 97", title="Jam",
        tracknumber="2")
    (music / "Other Artist/Some Album/02 - Closing.lrc").write_text("[00:01.00]la la\n")
    cfg = Config(music_dir=music, work_dir=tmp_path / "work", staging_dir=tmp_path / "staging")
    return cfg


def state(cfg):
    """Every file (relative path) with its full raw tags: compares layout and tags exactly."""
    out = {}
    for p in sorted(cfg.music_dir.rglob("*")):
        if p.is_file():
            if core.is_audio(p):
                f = mutagen.File(p)
                out[p.relative_to(cfg.music_dir).as_posix()] = sorted((k, str(v)) for k, v in (f.tags or {}).items())
            else:
                out[p.relative_to(cfg.music_dir).as_posix()] = p.read_bytes()
    return out
