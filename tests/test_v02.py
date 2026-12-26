import io
import json
import shutil
import subprocess
import urllib.parse

import pytest
from conftest import needs_ffmpeg, put, state
from PIL import Image

from tuneup import artist_photos, audit, backup, core, journal, lyrics, mergeshows, proposals, schedule, soulseek

pytestmark = needs_ffmpeg


# ---------- artist photos ----------

def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "JPEG")
    return out.getvalue()


JPEG = _jpeg()


def test_artist_photos_create_only_and_undo(lib, monkeypatch):
    (lib.music_dir / "Other Artist/artist.png").write_bytes(b"mine")
    lib.photo_skip = ["Jam Band"]
    before = state(lib)
    monkeypatch.setattr(artist_photos, "deezer", lambda cfg, name: ("https://img.example/x.jpg", "https://www.deezer.com/artist/1"))
    monkeypatch.setattr(core, "http", lambda cfg, url, raw=False, **k: JPEG + bytes(6000))
    artist_photos.run(lib)
    assert (lib.music_dir / "the band/artist.jpg").exists()
    assert not (lib.music_dir / "Jam Band/artist.jpg").exists()  # skip list
    assert (lib.music_dir / "Other Artist/artist.png").read_bytes() == b"mine"  # never replaced
    assert not (lib.music_dir / "Other Artist/artist.jpg").exists()
    journal.undo(lib, last=True, yes=True)
    assert state(lib) == before


def test_deezer_needs_exact_name_and_prefers_fans(lib, monkeypatch):
    data = {"data": [{"id": 1, "name": "The Band (tribute)", "picture_xl": "a", "nb_fan": 9},
                     {"id": 2, "name": "the band", "picture_xl": "b", "nb_fan": 5},
                     {"id": 3, "name": "The Band", "picture_xl": "c", "nb_fan": 50}]}
    monkeypatch.setattr(core, "http", lambda cfg, url, **k: data)
    assert artist_photos.deezer(lib, "The Band")[0] == "c"
    assert artist_photos.deezer(lib, "Band") is None


# ---------- lyrics ----------

def fake_lrclib(responses):
    def http(cfg, url, **k):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        return responses.get((url.split("?")[0].rsplit("/", 1)[-1], q.get("track_name")))
    return http


def test_lyrics_rules(lib, monkeypatch):
    lib.lyrics_skip_artists = ["Other Artist"]
    synced = "[00:01.00]la"
    monkeypatch.setattr(core, "http", fake_lrclib({
        ("get", "Song Two"): {"duration": 4, "syncedLyrics": synced, "plainLyrics": "la"},  # within 3 s -> .lrc
        ("get", "track_01"): {"duration": 60, "syncedLyrics": synced},  # wrong length: no synced
        ("search", "track_01"): [{"trackName": "track_01", "artistName": "the band", "duration": 60,
                                  "syncedLyrics": synced, "plainLyrics": "words"}],
        ("search", "Intro"): [{"trackName": "Intro", "artistName": "Jam Band", "plainLyrics": "x", "syncedLyrics": synced}],
        ("search", "Opening"): [{"trackName": "Opening", "artistName": "Other Artist", "plainLyrics": "y"}],
    }))
    jam = lib.music_dir / "Jam Band/1997-11-22 Hampton"
    for p in jam.iterdir():
        core.set_tags(core.read(p), {"album": "Jam Band · 1997-11-22 · Hampton Coliseum, Hampton, VA"})
    core.set_tags(core.read(jam / "01 Intro.mp3"), {"title": "Tuning"})  # skipped title
    before = state(lib)
    lyrics.run(lib)
    g = lib.music_dir / "the band/greatest"
    assert (g / "02 song two.lrc").read_text().strip() == synced
    assert (g / "track_01.txt").read_text().strip() == "words" and not (g / "track_01.lrc").exists()
    assert not (jam / "01 Intro.txt").exists()  # tuning skipped
    assert not any(p.suffix in (".lrc", ".txt") for p in (lib.music_dir / "Other Artist/Some Album").iterdir()
                   if p.name != "02 - Closing.lrc")  # skip-artist
    journal.undo(lib, last=True, yes=True)
    assert state(lib) == before


def test_live_lyrics_plain_only_exact_match(lib, monkeypatch):
    jam = lib.music_dir / "Jam Band/1997-11-22 Hampton"
    for p in jam.iterdir():
        core.set_tags(core.read(p), {"album": "Jam Band · 1997-11-22 · Hampton"})
    monkeypatch.setattr(core, "http", fake_lrclib({
        ("search", "Jam"): [{"trackName": "Jam (live)", "artistName": "Jam Band", "plainLyrics": "p", "syncedLyrics": "[00:01]s"}],
        ("search", "Intro"): [{"trackName": "Intro", "artistName": "Jam Band", "plainLyrics": "p", "syncedLyrics": "[00:01]s"}],
    }))
    lib.lyrics_skip_titles = r"^$"
    lyrics.run(lib, [jam])
    assert (jam / "01 Intro.txt").exists() and not (jam / "01 Intro.lrc").exists()
    assert (jam / "02 Jam.txt").exists()  # "(live)" is ignored by the normalised match


# ---------- merge shows ----------

needs_fpcalc = pytest.mark.skipif(not shutil.which("fpcalc"), reason="fpcalc not installed")


@needs_fpcalc
def test_merge_shows_keeps_better_copy_and_undoes(lib, tones):
    main_album = "Jam Band · 2001-04-05 · Somewhere, City"
    put(tones, lib.music_dir, "Jam Band/2001-04-05 Somewhere/01 - Song.mp3", "song.mp3", artist="Jam Band",
        album=main_album, title="Song", tracknumber="1", replaygain_track_gain="-1.00 dB")
    put(tones, lib.music_dir, "Jam Band/2001-04-05 Somewhere (source 2)/01 - Song.flac", "song.flac", artist="Jam Band",
        album=main_album + " (source 2)", title="Song", tracknumber="7", replaygain_track_gain="-3.00 dB")
    (lib.music_dir / "Jam Band/2001-04-05 Somewhere (source 2)/info.txt").write_text("taper notes")
    before, n = state(lib), core.count_audio(lib.music_dir)
    tsv = mergeshows.plan(lib)
    rows = core.read_tsv(tsv)
    assert len(rows) == 1 and rows[0]["keep"].endswith(".flac") and rows[0]["confidence"] == "HIGH"
    mergeshows.apply(lib, tsv)  # nothing approved yet
    assert state(lib) == before
    proposals.approve(lib, tsv)
    mergeshows.apply(lib, tsv, replaygain=False)
    kept = lib.music_dir / "Jam Band/2001-04-05 Somewhere/01 - Song.flac"
    t = core.read(kept)
    assert core.text(t, "album") == main_album and core.text(t, "tracknumber") == "1"
    assert core.text(t, "replaygain_track_gain") == "-3.00 dB"  # its own ReplayGain
    assert not (lib.music_dir / "Jam Band/2001-04-05 Somewhere (source 2)").exists()
    assert core.count_audio(lib.music_dir) == n - 1 and core.count_audio(lib.staging_dir) == 1
    journal.undo(lib, last=True, yes=True)
    assert state(lib) == before


@needs_fpcalc
def test_merge_shows_mp3_and_flac_in_one_folder(lib, tones):
    album = "Jam Band · 2002-02-02 · Hall, Town"
    put(tones, lib.music_dir, "Jam Band/2002-02-02 Hall/01 - Song.mp3", "song.mp3", artist="Jam Band", album=album, title="Song")
    put(tones, lib.music_dir, "Jam Band/2002-02-02 Hall/01 - Song.flac", "song.flac", artist="Jam Band", album=album, title="song")
    before = state(lib)
    tsv = mergeshows.plan(lib)
    proposals.approve(lib, tsv)
    mergeshows.apply(lib, tsv, replaygain=False)
    assert [p.name for p in (lib.music_dir / "Jam Band/2002-02-02 Hall").iterdir()] == ["01 - Song.flac"]
    assert core.text(core.read(lib.music_dir / "Jam Band/2002-02-02 Hall/01 - Song.flac"), "title") == "Song"
    journal.undo(lib, last=True, yes=True)
    assert state(lib) == before


@needs_fpcalc
def test_merge_shows_never_pairs_different_audio(lib, tones):
    album = "Jam Band · 2001-04-05 · Somewhere, City"
    put(tones, lib.music_dir, "Jam Band/A/01 - Song.mp3", "song.mp3", artist="Jam Band", album=album, title="Song")
    put(tones, lib.music_dir, "Jam Band/B/01 - Song.mp3", "a", artist="Jam Band", album=album + " (source 2)", title="Song")
    assert mergeshows.plan(lib) is None


def test_similarity_bounds():
    assert mergeshows.similarity([1] * 30, [1] * 30) == 1.0
    assert mergeshows.similarity([0] * 30, [0xFFFFFFFF] * 30) == 0.0
    assert mergeshows.similarity([1] * 5, [1] * 5) == 0.0


# ---------- genre fill ----------

def test_genre_fill_album_then_artist(lib, tones):
    core.set_tags(core.read(lib.music_dir / "the band/greatest/02 song two.mp3"), {"genre": "Rock"})
    put(tones, lib.music_dir, "the band/later/01 - x.mp3", "a", artist="the band", album="Later", title="x")
    rows = {(r["path"], r["field"]): r for r in core.read_tsv(proposals.propose(lib, "genres"))}
    first = rows[("the band/greatest/track_01.mp3", "genre")]
    assert first["new"] == "Rock" and first["confidence"] == "MEDIUM" and "album majority" in first["evidence"]
    later = rows[("the band/later/01 - x.mp3", "genre")]
    assert later["new"] == "Rock" and later["confidence"] == "LOW" and "artist majority" in later["evidence"]
    other = rows[("Jam Band/1997-11-22 Hampton/01 Intro.mp3", "genre")]
    assert other["new"] == ""


# ---------- schedule, audit check, backup watchdog ----------

def test_schedule_units(lib, tmp_path):
    lib.path = tmp_path / "tuneup.toml"
    u = schedule.units(lib)
    assert "tuneup-backup.timer" not in u and "tuneup-audit.timer" in u
    lib.backup_remote = "remote:Backups"
    u = schedule.units(lib)
    assert {"tuneup-backup.service", "tuneup-backup.timer", "tuneup-backup-watchdog.timer", "tuneup-notify-failure@.service"} <= set(u)
    assert "OnFailure=tuneup-notify-failure@%N.service" in u["tuneup-backup.service"]
    assert "notify-failure %i" in u["tuneup-notify-failure@.service"]
    assert "audit --check" in u["tuneup-audit.service"]


def test_schedule_install_asks_and_writes(lib, tmp_path):
    lib.path, where, calls = tmp_path / "tuneup.toml", tmp_path / "units", []
    fake = lambda cmd, *a, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, stdout="yes")
    linux = lambda: "Linux"
    schedule.install(lib, dry_run=True, run=fake, system=linux, where=where)
    schedule.install(lib, inp=lambda q: "n", run=fake, system=linux, where=where)
    assert not where.exists() and calls == []
    schedule.install(lib, inp=lambda q: "y", run=fake, system=linux, where=where)
    assert (where / "tuneup-audit.timer").exists()
    assert ["systemctl", "--user", "enable", "--now", "tuneup-audit.timer"] in calls
    schedule.remove(lib, run=fake, system=linux, where=where)
    assert not list(where.glob("tuneup-*"))


def test_schedule_other_os_prints_instructions(lib, tmp_path, capsys):
    lib.path = tmp_path / "tuneup.toml"
    for name, word in [("Darwin", "launchctl"), ("Windows", "schtasks")]:
        schedule.install(lib, system=lambda n=name: n, where=tmp_path / "u")
        assert word in capsys.readouterr().out
    assert not (tmp_path / "u").exists()


def test_audit_check_against_baseline(lib, tones):
    audit.accept(lib)
    assert audit.check(lib) == 0
    put(tones, lib.music_dir, "the band/greatest/track_09.mp3", "a", artist="the band", album="Greatest", title="track_09")
    assert audit.check(lib) == 1  # more junk titles than accepted
    audit.accept(lib)
    p = lib.music_dir / "the band/greatest/track_09.mp3"
    p.rename(lib.work_dir / "gone.mp3")
    assert audit.check(lib) == 1  # audio disappeared


def test_backup_watchdog(lib):
    lib.work_dir.mkdir(parents=True, exist_ok=True)
    log = lib.work_dir / "backup.log"
    assert backup.check(lib) == 1
    log.write_text("== 2000-01-01 04:30:00 done; failed: none\n")
    assert backup.check(lib) == 1
    import time
    log.write_text(f"== {time.strftime('%Y-%m-%d %H:%M:%S')} done; failed: none\n"
                   f"== {time.strftime('%Y-%m-%d %H:%M:%S')} done (dry run); failed: none\n")
    assert backup.check(lib) == 0


def test_notify_skipped_without_url(lib):
    assert core.notify(lib, "t", "m") is False


# ---------- soulseek retry ----------

def test_soulseek_retry_holds_other_tapings(lib, monkeypatch):
    soulseek.save(lib, "verified.json", {"Jam Band/1997-11-22 Hampton": [{"verdict": "different-source"}],
                                         "the band/greatest": [{"verdict": "mismatch"}]})
    seen = []
    monkeypatch.setattr(soulseek, "targets", lambda cfg: {"Jam Band/1997-11-22 Hampton": [("x", "t", 1, "Jam Band", "a")],
                                                          "the band/greatest": [("y", "t", 1, "the band", "Greatest")]})
    monkeypatch.setattr(soulseek, "search", lambda cfg, q: seen.append(q) or [])
    monkeypatch.setattr(soulseek.time, "sleep", lambda s: None)
    b1 = soulseek.retry(lib)
    assert b1 == "retry-1"
    assert json.loads((lib.work_dir / "soulseek/retry-1/hold.json").read_text()) == ["Jam Band/1997-11-22 Hampton"]
    assert all("Jam Band" not in q for q in seen) and any("the band" in q for q in seen)
    assert set(json.loads((lib.work_dir / "soulseek/retry-1/cands.json").read_text())) == {"the band/greatest"}
    assert soulseek.retry(lib) == "retry-2"
    assert (lib.work_dir / "soulseek/verified.json").exists()  # first batch untouched


def test_cli_wires_new_commands(lib, tmp_path, capsys):
    from tuneup import cli, config
    path = tmp_path / "tuneup.toml"
    path.write_text(config.dump({"music_dir": str(lib.music_dir), "work_dir": str(lib.work_dir),
                                 "staging_dir": str(lib.staging_dir)}), encoding="utf-8")
    for args in (["schedule", "install", "--dry-run"], ["backup", "--check"], ["audit", "--accept"], ["audit", "--check"]):
        cli.main(["--config", str(path), *args])
    out = capsys.readouterr().out
    assert "tuneup-audit.timer" in out and "baseline accepted" in out


def test_backup_never_mirrors_an_unmounted_library(lib, monkeypatch):
    from types import SimpleNamespace
    ran = []
    lib.backup_remote = "remote:Backups"
    monkeypatch.setattr(backup.shutil, "which", lambda name: name)
    monkeypatch.setattr(backup.subprocess, "run", lambda cmd, **kw: ran.append(cmd) or SimpleNamespace(returncode=0, stdout=""))
    monkeypatch.setattr(backup.core, "notify", lambda *a: True)
    assert backup.run(lib) == 0 and any(str(lib.music_dir) in c for c in ran)
    ran.clear()
    empty = lib.music_dir.parent / "unmounted"
    empty.mkdir()
    lib.music_dir = empty
    assert backup.run(lib) == 1
    assert ran and not any(str(empty) in c for c in ran)
