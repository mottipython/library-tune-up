import os
import shutil
import subprocess

import mutagen
import pytest
from conftest import needs_ffmpeg, put

from tuneup import core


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


def swap_tsv(tmp_path, library_path, new):
    row = {"library_path": library_path, "new_path": str(new), "verdict": "ok", "approve": "y"}
    return core.write_tsv(tmp_path / "swap.tsv", [row], list(row))


def test_swap_stays_inside_music_dir(lib, tones, tmp_path):
    from tuneup import soulseek
    victim = put(tones, tmp_path, "elsewhere/v.mp3", "a", title="keep me")
    before = victim.read_bytes()
    with pytest.raises(core.TuneupError):
        soulseek.swap(lib, swap_tsv(tmp_path, "../elsewhere/v.mp3", tones["c"]))
    assert victim.read_bytes() == before


def slugs(tmp_path, folder):
    from PIL import Image
    art = tmp_path / "art"
    art.mkdir(exist_ok=True)
    Image.new("RGB", (50, 50), "red").save(art / "s.png")
    row = {"folder": folder, "slug": "s", "line1": "a", "line2": "b", "line3": "c"}
    return core.write_tsv(tmp_path / "slugs.tsv", [row], list(row)), art


def test_covers_place_stays_inside_music_dir(lib, tmp_path):
    from tuneup import covers
    (tmp_path / "elsewhere").mkdir()
    covers.place(lib, *slugs(tmp_path, "../elsewhere"))
    assert not (tmp_path / "elsewhere/cover.jpg").exists()


def test_swap_keeps_plain_lyrics(lib, any_recording, tones, tmp_path):
    from tuneup import soulseek
    put(tones, lib.music_dir, "s/1.mp3", "a", title="x")
    (lib.music_dir / "s/1.txt").write_text("words")
    soulseek.swap(lib, swap_tsv(tmp_path, "s/1.mp3", tones["c"]))
    assert (lib.music_dir / "s/1.txt").exists()


def test_swap_does_not_keep_peer_artwork(lib, any_recording, tones, tmp_path):
    from tuneup import embed, soulseek
    put(tones, lib.music_dir, "s/1.mp3", "a", title="x")
    peer = put(tones, tmp_path, "dl/1.mp3", "c")
    embed.set_pictures(peer, [(b"peer art", "image/jpeg", 3, "")])
    soulseek.swap(lib, swap_tsv(tmp_path, "s/1.mp3", peer))
    assert embed.pictures(lib.music_dir / "s/1.mp3") == []


def test_non_latin_names_stay_distinct():
    from tuneup import artist_photos, audit, live, lyrics, mb
    for norm in (artist_photos.norm, audit.norm_name, live.norm, lyrics.norm, mb.norm):
        assert norm("Кино") != norm("Алиса"), norm.__module__
        assert norm("が") != norm("か"), norm.__module__
        assert norm("Motörhead") == norm("MOTORHEAD"), norm.__module__
    assert mb.sim("椎名林檎", "宇多田ヒカル") < 0.5


def test_dated_release_needs_the_exact_date(lib, monkeypatch):
    from tuneup import covers
    monkeypatch.setattr(core, "http", lambda cfg, url, **k: {"release-groups": [{"id": "x", "title": "Live 11/5/77"}]})
    monkeypatch.setattr(covers, "caa", lambda cfg, rgid: b"img")
    assert covers.from_dated_release(lib, "Band", "1977-01-05") is None
    assert covers.from_dated_release(lib, "Band", "1977-11-05")


def test_embed_keeps_the_year_of_id3v23_files(lib, tones, tmp_path):
    from mutagen.id3 import ID3, TYER

    from tuneup import embed
    p = tmp_path / "old.mp3"
    shutil.copy(tones["a"], p)
    ID3(p).delete()
    tags = ID3()
    tags.add(TYER(encoding=1, text="1977"))
    tags.save(p, v2_version=3)
    embed.set_pictures(p, [(b"x", "image/jpeg", 3, "")])
    assert "TYER" in ID3(p, translate=False)


def test_setup_keeps_other_settings(tmp_path):
    from tuneup import config, setup
    (tmp_path / "Music").mkdir()
    path = tmp_path / "tuneup.toml"
    path.write_text(f'music_dir = "{tmp_path}/Music"\nstatus_port = 9999\n[backup]\nremote = "r:B"\n'
                    'secrets = ["keys.txt"]\n[artist_photos.aliases]\n"A B" = "C"\n[lyrics]\nskip_artists = ["X"]\n')
    before = config.load(path)
    setup.setup(path, inp=lambda q: "y" if q.startswith("\nOverwrite") else "",
                run=lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=""), which=lambda t: None)
    after = config.load(path)
    for name in ("status_port", "backup_secrets", "photo_aliases", "lyrics_skip_artists", "backup_remote"):
        assert getattr(after, name) == getattr(before, name), name


def test_failed_lyrics_lookup_is_retried(lib, monkeypatch):
    from tuneup import lyrics
    monkeypatch.setattr(core, "http", lambda *a, **k: None)
    with pytest.raises(core.TuneupError):
        lyrics.run(lib)
    assert not any("notfound" in x for x in core.read_lines(lib.work_dir / "lyrics_log.tsv"))


def test_failed_search_is_not_saved_as_no_results(lib, monkeypatch):
    from tuneup import soulseek
    lib.slskd_url = "http://127.0.0.1:1"
    monkeypatch.setattr(core, "http", lambda *a, **k: None)
    monkeypatch.setattr(soulseek.time, "sleep", lambda s: None)
    monkeypatch.setattr(soulseek.time, "time", iter(range(0, 10**6, 100)).__next__)
    monkeypatch.setattr(soulseek, "targets", lambda cfg: {"a": [("a/1.mp3", "T", 100, "Artist", "Album")]})
    monkeypatch.setattr(core, "status", lambda *a, **k: None)
    with pytest.raises(core.TuneupError):
        soulseek.find(lib)
    assert soulseek.load(lib, "cands.json", {}) == {}
    assert all(q.strip() for q in soulseek.queries("A", "")[0])


def test_verify_rechecks_missing_downloads(lib, any_recording, tmp_path):
    from tuneup import soulseek
    lib.slskd_downloads = tmp_path / "dl"
    top = [[1, 0, "x\\y", "u", True, 0, 0, {"the band/greatest/track_01.mp3": ["x\\y\\1.mp3", 1, 0]}]]
    soulseek.save(lib, "cands.json", {"k": {"top": top, "live": False}})
    soulseek.save(lib, "sched.json", {"k": {"status": "done", "idx": 0, "folder": "x\\y"}})
    soulseek.verify(lib)
    (tmp_path / "dl/y").mkdir(parents=True)
    shutil.copy(lib.music_dir / "the band/greatest/track_01.mp3", tmp_path / "dl/y/1.mp3")
    soulseek.verify(lib)
    assert soulseek.load(lib, "verified.json", {})["k"][0]["verdict"] == "ok"


def test_failed_musicbrainz_request_is_retried(lib, monkeypatch):
    from tuneup import mb
    replies = iter([None, {"artists": []}])
    monkeypatch.setattr(mb, "_cache", {})
    monkeypatch.setattr(core, "http", lambda *a, **k: next(replies))
    assert mb.mb(lib, "artist", query="x") is None
    assert mb.mb(lib, "artist", query="x") == {"artists": []}


def test_undo_works_after_relative_folder_arguments(lib, monkeypatch, tmp_path):
    from PIL import Image

    from tuneup import cli, config, embed, journal
    album = lib.music_dir / "Other Artist/Some Album"
    Image.new("RGB", (50, 50), "red").save(album / "cover.jpg")
    toml = tmp_path / "tuneup.toml"
    toml.write_text(config.dump({"music_dir": lib.music_dir, "work_dir": lib.work_dir, "staging_dir": lib.staging_dir}))
    monkeypatch.chdir(lib.music_dir)
    cli.main(["--config", str(toml), "embed-covers", "Other Artist/Some Album"])
    song = album / "01 - Opening.flac"
    assert embed.pictures(song)
    monkeypatch.chdir(tmp_path)
    journal.undo(lib, last=True, yes=True)
    assert embed.pictures(song) == []


def test_undo_removes_created_file_outside_music(lib, tmp_path):
    from tuneup import journal
    out = tmp_path / "other/cover.jpg"
    out.parent.mkdir()
    with core.writer(lib, "covers") as run:
        out.write_bytes(b"x")
        run.created(out)
    journal.undo(lib, last=True, yes=True)
    assert not out.exists()


def test_error_page_is_not_saved_as_artist_photo(lib, monkeypatch):
    from tuneup import artist_photos
    monkeypatch.setattr(artist_photos, "deezer", lambda cfg, name: ("https://img.example/x", "src"))
    monkeypatch.setattr(core, "http", lambda *a, **k: b"<html>quota exceeded</html>" * 300)
    artist_photos.run(lib)
    assert not list(lib.music_dir.rglob("artist.jpg"))


def test_bad_cover_download_does_not_abort_the_run(lib, monkeypatch):
    from tuneup import covers
    lib.musicbrainz_contact = "x@example.invalid"
    monkeypatch.setattr(covers, "from_musicbrainz", lambda *a: (b"<html>", "Cover Art Archive: x"))
    monkeypatch.setattr(covers, "from_dated_release", lambda *a: None)
    covers.fetch(lib)
    assert (lib.music_dir / "the band/greatest/cover.jpg").exists()


def test_covers_place_dry_run_writes_nothing(lib, tmp_path):
    from tuneup import cli, config
    toml = tmp_path / "tuneup.toml"
    toml.write_text(config.dump({"music_dir": lib.music_dir, "work_dir": lib.work_dir, "staging_dir": lib.staging_dir}))
    tsv, art = slugs(tmp_path, "the band/greatest")
    cli.main(["--config", str(toml), "covers", "place", str(tsv), str(art), "--dry-run"])
    assert not (lib.music_dir / "the band/greatest/cover.jpg").exists()


def test_soulseek_dry_run_never_downloads(lib, monkeypatch, tmp_path):
    from tuneup import cli, config, soulseek
    toml = tmp_path / "tuneup.toml"
    toml.write_text(config.dump({"music_dir": lib.music_dir, "work_dir": lib.work_dir, "staging_dir": lib.staging_dir}))
    ran = []
    monkeypatch.setattr(soulseek, "run", lambda *a: ran.append(a))
    cli.main(["--config", str(toml), "soulseek", "run", "--dry-run"])
    assert not ran


def test_folder_parts_with_en_dashes():
    from tuneup import live
    assert live.folder_parts("1977\u201305\u201308 Cornell") == ("1977-05-08", None, "Cornell")


def test_systemd_command_survives_odd_paths(lib, tmp_path):
    import shlex

    from tuneup import schedule
    lib.path = tmp_path / "Motti's $HOME" / "tuneup.toml"
    words = shlex.split(schedule.command(lib, "backup"))
    assert str(lib.path) in [w.replace("$$", "$") for w in words]
    assert "$$HOME" in schedule.command(lib, "backup")


def test_launchd_arguments_keep_spaces(lib, tmp_path):
    import plistlib

    from tuneup import schedule
    lib.path = tmp_path / "My Music & more" / "tuneup.toml"
    text = schedule.other_os(lib, "Darwin")
    plist = text[text.index("<?xml"): text.index("</plist>") + 8]
    assert str(lib.path) in plistlib.loads(plist.encode())["ProgramArguments"]


def test_schedule_install_reports_systemctl_failure(lib, tmp_path):
    from tuneup import schedule
    lib.path = tmp_path / "tuneup.toml"
    with pytest.raises(core.TuneupError):
        schedule.install(lib, assume_yes=True, system=lambda: "Linux", where=tmp_path / "units",
                         run=lambda cmd, *a, **k: subprocess.CompletedProcess(cmd, 1, stdout="yes"))


def test_status_reads_db_with_hash_in_path(lib, tmp_path):
    import sqlite3

    from tuneup import status
    lib.navidrome_db = tmp_path / "data #1" / "navidrome.db"
    lib.navidrome_db.parent.mkdir()
    db = sqlite3.connect(lib.navidrome_db)
    db.execute("create table media_file (missing int)")
    db.execute("insert into media_file values (0)")
    db.commit()
    db.close()
    assert status.snapshot(lib).get("tracks") == 1
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("data")) == ["data #1"]


def test_audit_check_fails_without_music_dir(lib, tmp_path):
    from tuneup import audit
    lib.music_dir = tmp_path / "unmounted"
    with pytest.raises(core.TuneupError):
        audit.check(lib)
    assert not audit.baseline_path(lib).exists()


def test_replaygain_failure_is_an_error(lib, monkeypatch):
    from tuneup import replaygain
    monkeypatch.setattr(replaygain.shutil, "which", lambda t: "/bin/rsgain")
    monkeypatch.setattr(replaygain.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "boom"))
    with pytest.raises(core.TuneupError):
        replaygain.run(lib, [lib.music_dir / "the band/greatest"])


def test_track_number_from_disc_prefixed_name(lib, tones):
    from tuneup import proposals
    put(tones, lib.music_dir, "x/y/2-05 - Song.mp3", "a", artist="X", album="Y", title="Song")
    tracks, _ = core.scan(lib)
    row = next(r for r in proposals.p_numbers_years(lib, tracks) if r["field"] == "tracknumber")
    assert row["new"] == "5"


@needs_ffmpeg
def test_audio_md5_sees_bits_below_16(tmp_path):
    hi, lo = tmp_path / "24.flac", tmp_path / "16.flac"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.5*sin(2*PI*440*t):d=2:s=48000",
                    "-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24", str(hi)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(hi), "-sample_fmt", "s16", str(lo)], check=True)
    assert core.audio_md5(hi) != core.audio_md5(lo)


def test_names_ignore_invisible_characters():
    from tuneup import artist_photos, audit, live, lyrics, mb
    for norm in (artist_photos.norm, audit.norm_name, live.norm, lyrics.norm, mb.norm):
        assert norm("\u2764\ufe0f") != norm("\u2600\ufe0f"), norm.__module__  # heart, sun
        assert norm("I \u2764\ufe0f U") == norm("I \u2764 U"), norm.__module__
        assert norm("Fo\u00ado\u200b") == norm("Foo"), norm.__module__
        assert norm("\u0439") != norm("\u0438"), norm.__module__  # Cyrillic short i keeps its mark
    for norm in (audit.norm_name, live.norm, lyrics.norm, mb.norm):
        assert norm("Don\u00b4t Stop") == norm("Don't Stop"), norm.__module__


@needs_ffmpeg
def test_damaged_download_is_not_ok_and_good_ones_are(tmp_path):
    from tuneup import soulseek
    from tuneup.config import Config
    cfg = Config(music_dir=tmp_path, work_dir=tmp_path / "w", staging_dir=tmp_path / "s")
    make = lambda name, *args: subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=d=30:a=0.3:c=pink:seed=1", *args,
                                               str(tmp_path / name)], check=True)
    make("a.flac")
    make("a.mp3")
    make("vbr.mp3", "-q:a", "2")
    make("noxing.mp3", "-q:a", "2", "-write_xing", "0")
    old, flac, mp3 = tmp_path / "a.mp3", (tmp_path / "a.flac").read_bytes(), (tmp_path / "a.mp3").read_bytes()
    (tmp_path / "tagged.flac").write_bytes(flac + b"TAG" + bytes(125))
    for good in ("a.flac", "tagged.flac", "vbr.mp3", "noxing.mp3"):
        assert soulseek.verdict(cfg, old, tmp_path / good, False)["verdict"] == "ok", good
    (tmp_path / "hole.flac").write_bytes(flac[: len(flac) // 2] + flac[len(flac) * 6 // 10:])
    (tmp_path / "short.mp3").write_bytes(mp3[: len(mp3) * 92 // 100])
    for bad in ("hole.flac", "short.mp3"):
        assert soulseek.verdict(cfg, old, tmp_path / bad, False)["verdict"] == "mismatch", bad


@pytest.mark.skipif(not shutil.which("rsgain"), reason="rsgain not installed")
def test_replaygain_goes_on_after_a_misnamed_file(lib, tones):
    from tuneup import replaygain
    wrong, right = lib.music_dir / "rg/1", lib.music_dir / "rg/2"
    wrong.mkdir(parents=True)
    right.mkdir()
    shutil.copy(tones["a"], wrong / "1.m4a")  # an MP3
    shutil.copy(tones["a"], right / "1.mp3")
    with pytest.raises(core.TuneupError):
        replaygain.run(lib, [wrong, right])
    assert any("replaygain" in k.lower() for k in mutagen.File(right / "1.mp3").tags.keys())


@needs_ffmpeg
def test_swapping_twice_leaves_staged_originals_alone(lib, any_recording, tones, tmp_path):
    from tuneup import soulseek
    put(tones, lib.music_dir, "s/1.mp3", "a", title="x")
    tsv = swap_tsv(tmp_path, "s/1.mp3", tones["d"])
    soulseek.swap(lib, tsv)
    staged = sorted(p for p in lib.staging_dir.rglob("*") if p.is_file())
    soulseek.swap(lib, tsv)
    assert sorted(p for p in lib.staging_dir.rglob("*") if p.is_file()) == staged


@needs_ffmpeg
def test_verify_again_keeps_rows_already_judged(lib, any_recording, tones, tmp_path):
    from tuneup import soulseek
    lib.slskd_downloads = tmp_path / "dl"
    (tmp_path / "dl/y").mkdir(parents=True)
    put(tones, lib.music_dir, "s/1.mp3", "a", title="One")
    put(tones, lib.music_dir, "s/2.mp3", "b", title="Two")
    new = tmp_path / "dl/y/1.flac"
    shutil.copy(tones["d"], new)
    files = {"s/1.mp3": ["x\\y\\1.flac", 1, 0], "s/2.mp3": ["x\\y\\2.flac", 1, 0]}
    soulseek.save(lib, "cands.json", {"k": {"top": [[2, 0, "x\\y", "u", True, 0, 0, files]], "live": False}})
    soulseek.save(lib, "sched.json", {"k": {"status": "done", "idx": 0, "folder": "x\\y"}})
    soulseek.verify(lib)
    soulseek.swap(lib, swap_tsv(tmp_path, "s/1.mp3", new))
    soulseek.verify(lib)
    rows = soulseek.load(lib, "verified.json", {})["k"]
    assert [(r["library_path"], r["verdict"]) for r in rows] == [("s/1.mp3", "ok"), ("s/2.mp3", "missing")]


def test_one_refused_search_does_not_stop_the_others(lib, monkeypatch):
    from tuneup import soulseek
    assert soulseek.queries("Beyonce", "4")[0] == ["Beyonce 4"]  # slskd answers 400 to "4"
    monkeypatch.setattr(soulseek.time, "sleep", lambda s: None)
    monkeypatch.setattr(soulseek, "targets", lambda cfg: {k: [(f"{k}/1.mp3", "T", 100, "Artist", k)] for k in ("aa", "bb", "cc")})
    monkeypatch.setattr(soulseek, "api", lambda cfg, method, path, body=None: {})

    def search(cfg, q):
        if "bb" in q:
            raise core.TuneupError("refused")
        return []

    monkeypatch.setattr(soulseek, "search", search)
    with pytest.raises(core.TuneupError):
        soulseek.find(lib)
    assert sorted(soulseek.load(lib, "cands.json", {})) == ["aa", "cc"]


def test_failures_cached_by_older_versions_are_retried(lib, monkeypatch):
    from tuneup import mb
    monkeypatch.setattr(mb, "_cache", {"artist?query=x": None})
    monkeypatch.setattr(core, "http", lambda *a, **k: {"artists": []})
    assert mb.mb(lib, "artist", query="x") == {"artists": []}


def test_folder_arguments_in_a_symlinked_library(lib, monkeypatch, tmp_path):
    from tuneup import cli, config
    link = tmp_path / "link"
    link.symlink_to(lib.music_dir)
    toml = tmp_path / "tuneup.toml"
    toml.write_text(config.dump({"music_dir": link, "work_dir": lib.work_dir, "staging_dir": lib.staging_dir}))
    monkeypatch.chdir(link)
    show = "Jam Band/1997-11-22 Hampton"
    cli.main(["--config", str(toml), "covers", "fetch", show])
    cli.main(["--config", str(toml), "covers", "prompts", show])
    row = core.read_tsv(lib.work_dir / "cover_prompts.slugs.tsv")[0]
    assert row["folder"] == show
    for folder in (show, str(lib.music_dir / show)):  # older versions wrote the real path
        tsv, art = slugs(tmp_path, folder)
        placed = (link / show / "cover.jpg").read_bytes()
        cli.main(["--config", str(toml), "covers", "place", str(tsv), str(art)])
        assert (link / show / "cover.jpg").read_bytes() != placed
        (link / show / "cover.jpg").write_bytes(b"old")


def test_setup_writes_back_any_valid_setting(tmp_path):
    import tomllib

    from tuneup import config, setup
    path = tmp_path / "tuneup.toml"
    path.write_text('music_dir = "C:\\\\Music"\n[lyrics]\nskip_titles = """jam|\ndrums\\tx"""\n'
                    '[artist_photos]\n"A B" = "C"\n[artist_photos.aliases]\n"A \\"x\\"" = "\u00e9\\u007f"\n[other]\nx = 1.5\n',
                    encoding="utf-8")
    assert tomllib.loads(config.dump(setup.existing(path))) == tomllib.loads(path.read_text(encoding="utf-8"))


def test_embed_keeps_the_year_of_id3v22_files(tones, tmp_path):
    from mutagen.id3 import ID3

    from tuneup import embed
    p = tmp_path / "old.mp3"
    shutil.copy(tones["a"], p)
    ID3(p).delete()
    p.write_bytes(b"ID3\x02\x00\x00\x00\x00\x00\x0b" + b"TYE\x00\x00\x05\x001977" + p.read_bytes())
    embed.set_pictures(p, [(b"x", "image/jpeg", 3, "")])
    tags = ID3(p, translate=False)
    assert tags.version[1] == 3 and "TYER" in tags


def test_cover_with_absurd_size_does_not_abort_the_run(lib, monkeypatch):
    import io
    import struct

    from PIL import Image

    from tuneup import covers
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "BMP")
    bomb = bytearray(out.getvalue())
    bomb[18:26] = struct.pack("<ii", 10**6, 10**6)
    lib.musicbrainz_contact = "x@example.invalid"
    monkeypatch.setattr(covers, "from_musicbrainz", lambda *a: (bytes(bomb), "Cover Art Archive: x"))
    monkeypatch.setattr(covers, "from_dated_release", lambda *a: None)
    covers.fetch(lib)
    assert (lib.music_dir / "the band/greatest/cover.jpg").exists()


def test_folder_parts_keeps_dashes_in_the_venue():
    from tuneup import live
    assert live.folder_parts("1997-11-22 \u2013 Joel \u2013 Winston\u2013Salem") == ("1997-11-22", None, "Joel \u2013 Winston\u2013Salem")


def test_systemd_program_path_keeps_its_dollar(lib, tmp_path, monkeypatch):
    from tuneup import schedule
    lib.path = tmp_path / "$x.toml"
    monkeypatch.setattr(schedule.sys, "executable", "/opt/a$b/python")
    assert schedule.command(lib, "backup").startswith("/opt/a$b/python ") and "/$$x.toml" in schedule.command(lib, "backup")


def test_backup_copies_db_with_hash_in_path(lib, tmp_path, monkeypatch):
    import sqlite3

    from tuneup import backup
    lib.backup_remote = "remote:Backups"
    lib.navidrome_db = tmp_path / "data #1" / "navidrome.db"
    lib.navidrome_db.parent.mkdir()
    db = sqlite3.connect(lib.navidrome_db)
    db.execute("create table media_file (missing int)")
    db.commit()
    db.close()
    monkeypatch.setattr(backup.shutil, "which", lambda name: name)
    monkeypatch.setattr(backup.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout=""))
    assert backup.run(lib) == 0
    copy = sqlite3.connect(lib.work_dir / "navidrome-db/navidrome.db")
    assert copy.execute("select count(*) from media_file").fetchone() == (0,)
    copy.close()


def test_track_number_is_not_taken_from_titles_or_dates():
    names = {"2-05 - Song": 5, "2-05 Song": 5, "01-05 - Song": 5, "12 - Song": 12, "01-99 Problems": 1, "02-1999": 2,
             "01-02 Medley": 1, "1997-11-22 Jam": 1997, "05-25-77 Jam": 5}
    assert {n: core.name_numbers(n)[1] for n in names} == names


def damaged(tones, root, rel, seed, keep, **tags):
    """30 s: 4 s of silence, then noise; all but the first `keep` bytes of audio zeroed."""
    from mutagen.flac import FLAC
    p = put(tones, root, rel, "d", **tags)
    one = "aformat=channel_layouts=mono:sample_rates=44100"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=d=4", "-f", "lavfi", "-i",
                    f"anoisesrc=d=26:seed={seed}", "-filter_complex", f"[0]{one}[a];[1]{one}[b];[a][b]concat=n=2:v=0:a=1", str(p)],
                   check=True)
    f = FLAC(p)
    f.update(tags)
    f.save()
    data = p.read_bytes()
    start = data.index(b"\xff\xf8", 1000) + keep
    p.write_bytes(data[:start] + bytes(len(data) - start))
    return p


@needs_ffmpeg
@pytest.mark.parametrize("keep", [0, 500, 5000])
def test_damaged_files_never_count_as_identical(lib, tones, tmp_path, keep):
    from tuneup import dupnums, mergeshows, proposals
    album = "Jam Band \u00b7 2001-04-05 \u00b7 Somewhere"
    a = damaged(tones, lib.music_dir, "J/A/01 - Song.flac", 3, keep, artist="J", album=album, title="Song", tracknumber="1")
    b = damaged(tones, lib.music_dir, "J/B/01 - Song.flac", 9, keep, artist="J", album=album + " (source 2)", title="Song", tracknumber="1")
    assert core.audio_md5(a) == core.audio_md5(b) == ""
    assert mergeshows.plan(lib) is None
    row = {"main": "J/A/01 - Song.flac", "other": "J/B/01 - Song.flac", "keep": "J/A/01 - Song.flac", "approve": "y"}
    mergeshows.apply(lib, core.write_tsv(tmp_path / "old.tsv", [row], list(row)), replaygain=False)
    assert a.exists() and b.exists()
    b = b.rename(a.with_name("02 - Song.flac"))
    assert not list(proposals.p_duplicates(lib, core.scan(lib, [a.parent])[0]))
    assert not any(i["sub"] for i in dupnums.plan_folder(lib, a.parent))


@pytest.mark.skipif(not shutil.which("rsgain"), reason="rsgain not installed")
@pytest.mark.parametrize("ext", ["wav", "aiff", "wma", "wv"])
def test_undo_restores_formats_without_easy_tags(lib, tones, ext):
    from mutagen import apev2, asf, id3

    from tuneup import journal, replaygain
    p = lib.music_dir / f"rg/1.{ext}"
    p.parent.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(tones["d"]), str(p)], check=True)
    f = mutagen.File(p)
    if f.tags is None:
        f.add_tags()
    if ext == "wma":
        f["Title"], f["WM/Picture"] = "T", [asf.ASFByteArrayAttribute(b"\x00picture")]
    elif ext == "wv":
        f["Title"], f["Cover Art (Front)"] = "T", apev2.APEValue(b"x.jpg\x00\xff\xd8", apev2.BINARY)
    else:
        for frame in (id3.TIT2(encoding=1, text="T"), id3.COMM(encoding=3, lang="eng", desc="a:b", text=["c"]),
                      id3.TXXX(encoding=3, desc="REPLAYGAIN_TRACK_GAIN", text=["-9.00 dB"]),
                      id3.APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=b"picture")):
            f.tags.add(frame)
    f.save()
    tags = lambda: {k: repr(v) for k, v in mutagen.File(p).tags.items()}
    before = tags()
    replaygain.run(lib, [p.parent])
    assert tags() != before
    journal.undo(lib, last=True, yes=True)
    assert tags() == before


@needs_ffmpeg
def test_swap_keeps_own_comment_and_lyrics(lib, any_recording, tones, tmp_path):
    from mutagen import apev2
    from mutagen.id3 import COMM, ID3, TXXX, USLT

    from tuneup import journal, soulseek

    def note(p, who, gain="-1.00 dB"):
        tags = ID3(p)
        tags.add(COMM(encoding=3, lang="eng", desc="", text=[f"{who} comment"]))
        tags.add(COMM(encoding=3, lang="eng", desc="iTunNORM", text=[who]))
        tags.add(USLT(encoding=3, lang="eng", desc="", text=f"{who} lyrics"))
        tags.add(TXXX(encoding=3, desc="REPLAYGAIN_TRACK_GAIN", text=[gain]))
        tags.save()
        ape = apev2.APEv2()
        ape["REPLAYGAIN_TRACK_GAIN"] = gain
        ape.save(p)

    peer = put(tones, tmp_path, "dl/1.mp3", "c", title="peer")
    note(peer, "peer")
    for n, new in ((1, peer), (2, tones["d"])):
        p = put(tones, lib.music_dir, f"s/{n}.mp3", "a", title="x")
        note(p, "own")
        before = core.sha1(p)
        soulseek.swap(lib, swap_tsv(tmp_path, f"s/{n}.mp3", new))
        now = mutagen.File(p.with_suffix(new.suffix))
        shown = " ".join(f"{k}={v}" for k, v in now.tags.items()).lower()
        assert "own comment" in shown and "own lyrics" in shown
        assert "peer" not in shown and "replaygain" not in shown and "itunnorm" not in shown
        with pytest.raises(apev2.APENoHeaderError):
            apev2.APEv2(p.with_suffix(new.suffix))
        journal.undo(lib, last=True, yes=True)
        assert core.sha1(p) == before


def test_undo_last_takes_the_newest_run_within_a_second(lib, monkeypatch):
    import json

    from tuneup import journal
    real = core.time.strftime
    monkeypatch.setattr(core.time, "strftime", lambda f, *a: "20260101-000000" if f == "%Y%m%d-%H%M%S" else real(f, *a))
    kinds = ["reorg", "covers", "lyrics", "covers", "apply"]
    for n, kind in enumerate(kinds):
        with core.writer(lib, kind) as run:
            (lib.music_dir / f"{n}.txt").write_text("x")
            run.created(lib.music_dir / f"{n}.txt")
    assert [r["kind"] for r in journal.runs(lib)] == kinds
    for n, r in enumerate(journal.runs(lib)):  # as older versions left them
        info = json.loads((r["dir"] / "run.json").read_text())
        del info["started_ns"]
        (r["dir"] / "run.json").write_text(json.dumps(info))
        os.utime(r["dir"] / "after.jsonl", ns=(n * 10**6, n * 10**6))
    assert [r["kind"] for r in journal.runs(lib)] == kinds
    journal.undo(lib, last=True, yes=True)
    assert not (lib.music_dir / "4.txt").exists() and (lib.music_dir / "3.txt").exists()


def test_undo_last_skips_dry_runs(lib):
    from tuneup import covers, journal
    covers.fetch(lib)
    assert list(lib.music_dir.rglob("cover.jpg"))
    covers.fetch(lib, dry_run=True)
    with core.writer(lib, "embed-covers"):
        pass
    journal.undo(lib, last=True, yes=True)
    assert not list(lib.music_dir.rglob("cover.jpg"))
    with pytest.raises(core.TuneupError):
        journal.undo(lib, last=True, yes=True)


@needs_ffmpeg
def test_undo_of_a_swap_leaves_a_file_moved_later_alone(lib, any_recording, tones, tmp_path, capsys):
    from tuneup import journal, soulseek
    for n in (1, 2):
        put(tones, lib.music_dir, f"s/{n}.mp3", "a", title="x")
        (lib.music_dir / f"s/{n}.lrc").write_text("la")
    rows = [{"library_path": f"s/{n}.mp3", "new_path": str(tones["d"]), "verdict": "ok", "approve": "y"} for n in (1, 2)]
    soulseek.swap(lib, core.write_tsv(tmp_path / "swap.tsv", rows, list(rows[0])))
    swap_id = journal.runs(lib)[-1]["id"]
    with core.writer(lib, "reorg") as run:
        run.move(lib.music_dir / "s/1.flac", lib.music_dir / "s/01 - One.flac")
    files = lambda: sorted(p.name for p in (lib.music_dir / "s").iterdir())
    now = files()
    with pytest.raises(core.TuneupError, match="moved since"):
        journal.undo(lib, swap_id, yes=True)
    assert files() == now
    journal.undo(lib, last=True, yes=True)  # the rename, after which the swap can be undone
    journal.undo(lib, swap_id, yes=True)
    assert files() == ["1.lrc", "1.mp3", "2.lrc", "2.mp3"]


@needs_ffmpeg
def test_forced_undo_of_a_swap_leaves_a_file_moved_later_alone(lib, any_recording, tones, tmp_path, capsys):
    from tuneup import journal, soulseek
    for n in (1, 2):
        put(tones, lib.music_dir, f"s/{n}.mp3", "a", title="x")
        (lib.music_dir / f"s/{n}.lrc").write_text("la")
    rows = [{"library_path": f"s/{n}.mp3", "new_path": str(tones["d"]), "verdict": "ok", "approve": "y"} for n in (1, 2)]
    soulseek.swap(lib, core.write_tsv(tmp_path / "swap.tsv", rows, list(rows[0])))
    swap_id = journal.runs(lib)[-1]["id"]
    with core.writer(lib, "reorg") as run:
        run.move(lib.music_dir / "s/1.flac", lib.music_dir / "s/01 - One.flac")
    journal.undo(lib, swap_id, yes=True, force=True)
    assert "left alone" in capsys.readouterr().out
    assert sorted(p.name for p in (lib.music_dir / "s").iterdir()) == ["01 - One.flac", "01 - One.lrc", "2.lrc", "2.mp3"]
    assert (lib.staging_dir / "replaced/s/1.mp3").exists()


@pytest.mark.parametrize("code, listing, journal, mirrored", [
    (0, "20260101-000000-covers/\n", False, False),  # the backup has a journal, this folder does not
    (1, "", False, False),  # the remote cannot be read
    (3, "", False, True),  # first backup
    (0, "20260101-000000-covers/\n", True, True)])
def test_backup_never_mirrors_a_fresh_work_folder(lib, monkeypatch, code, listing, journal, mirrored):
    from tuneup import backup
    if journal:
        with core.writer(lib, "covers"):
            pass
    lib.backup_remote, ran = "remote:Backups", []

    def rclone(cmd, **k):
        ran.append(cmd)
        return subprocess.CompletedProcess(cmd, *((code, listing) if cmd[1] == "lsf" else (0, "")))

    monkeypatch.setattr(backup.shutil, "which", lambda name: name)
    monkeypatch.setattr(backup.subprocess, "run", rclone)
    assert backup.run(lib) == (0 if mirrored else 1)
    assert any(c[1] == "sync" and c[2] == str(lib.work_dir) for c in ran) == mirrored
    assert any(c[1] == "sync" and c[2] == str(lib.music_dir) for c in ran)


def test_reorg_reads_disc_and_track_from_the_file_name(lib, tones):
    from tuneup import reorg
    names = ["1-05 - One.mp3", "2-05 - Two.mp3", "2-06 Three.mp3"]
    for n in names:
        put(tones, lib.music_dir, f"X/Y/{n}", "a", artist="X", album="Y", title=n[5:-4].strip(" -"))
    put(tones, lib.music_dir, "X/Z/01-99 Problems.mp3", "a", artist="X", album="Z", title="99 Problems")
    new = {r["old"]: r["new"] for r in core.read_tsv(reorg.plan(lib)) if r["old"].startswith("X/")}
    assert new == {"X/Y/1-05 - One.mp3": "X/Y/1-05 - One.mp3", "X/Y/2-05 - Two.mp3": "X/Y/2-05 - Two.mp3",
                   "X/Y/2-06 Three.mp3": "X/Y/2-06 - Three.mp3", "X/Z/01-99 Problems.mp3": "X/Z/01 - 99 Problems.mp3"}


needs_fpcalc = pytest.mark.skipif(not (shutil.which("fpcalc") and shutil.which("ffmpeg")), reason="fpcalc or ffmpeg not installed")


def other_end(tones, out, start=15):
    """The test song up to `start` seconds, then different music of the same total length."""
    other = "aevalsrc=0.5*sin(2*PI*t*(500+300*sin(0.9*t)))+0.3*sin(2*PI*t*(1400+200*sin(1.7*t))):d=25"
    join = f"[0]atrim=0:{start}[a];[1]atrim={start}[b];[a][b]concat=v=0:a=1" if start else "[1]anull"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(tones["song.flac"]), "-f", "lavfi", "-i", other, "-filter_complex", join,
                    str(out)], check=True)
    return out


@needs_fpcalc
@pytest.mark.parametrize("case", ["same", "late start", "other", "other end", "short", "silent", "cancels out",
                                  "broken fpcalc", "no fpcalc"])
def test_swap_takes_only_the_same_recording(lib, tones, tmp_path, monkeypatch, capsys, case):
    from tuneup import soulseek
    old = put(tones, lib.music_dir, "s/1.mp3", "a" if case == "short" else "song.mp3", title="x")
    new = tones["song.flac"]
    if case == "late start":
        new = tmp_path / "late.flac"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(tones["song.flac"]), "-af", "adelay=1300:all=1", str(new)], check=True)
    elif case.startswith("other"):
        new = other_end(tones, tmp_path / "other.flac", 15 if case == "other end" else 0)
    elif case == "short":
        new = tones["a"]
    elif case == "silent":
        new = tmp_path / "silent.flac"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc", "-t", "25", str(new)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(new), str(old)], check=True)
    elif case == "cancels out":  # left and right are opposite until the last 6 s, which are the same in both files
        new = tmp_path / "opposite.flac"
        for freq, out in ((500, old), (800, new)):
            left, right = (f"{sign}0.4*sin(2*PI*t*({freq}+200*sin(1.3*t)))*lt(t,40)+0.4*sin(2*PI*t*(400+200*sin(2*t)))*gte(t,40)"
                           for sign in ("", "-"))
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{left}|{right}':d=46", str(out)], check=True)
    elif case == "broken fpcalc":
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin/fpcalc").write_text("#!/bin/sh\nexit 2\n")
        (tmp_path / "bin/fpcalc").chmod(0o755)
        monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=os.pathsep)
    elif case == "no fpcalc":
        which = shutil.which
        monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name == "fpcalc" else which(name, *a, **k))
    before = core.sha1(old)
    soulseek.swap(lib, swap_tsv(tmp_path, "s/1.mp3", new))  # a file from an older version, without the same_recording column
    out = capsys.readouterr().out
    if case in ("same", "late start"):
        assert not old.exists() and (lib.music_dir / "s/1.flac").exists(), out
    else:
        assert core.sha1(old) == before and [p.name for p in old.parent.iterdir()] == ["1.mp3"]
        assert not list(lib.staging_dir.rglob("*.*")) and "skip s/1.mp3: " in out and "swapped 0" in out


@needs_fpcalc
def test_verify_shows_whether_it_is_the_same_recording(lib, tones, tmp_path, capsys):
    from tuneup import soulseek
    lib.slskd_downloads = tmp_path / "dl"
    (tmp_path / "dl/y").mkdir(parents=True)
    for n in (1, 2):
        put(tones, lib.music_dir, f"s/{n}.mp3", "song.mp3", title="x")
    shutil.copy(tones["song.flac"], tmp_path / "dl/y/1.flac")
    other_end(tones, tmp_path / "dl/y/2.flac")
    files = {f"s/{n}.mp3": [f"x\\y\\{n}.flac", 1, 0] for n in (1, 2)}
    soulseek.save(lib, "cands.json", {"k": {"top": [[2, 0, "x\\y", "u", True, 0, 0, files]], "live": False}})
    soulseek.save(lib, "sched.json", {"k": {"status": "done", "idx": 0, "folder": "x\\y"}})
    soulseek.verify(lib)
    out = capsys.readouterr().out
    assert "same recording yes" in out and "same recording no: " in out and "1 / 2 ok" in out
    rows = core.read_tsv(soulseek.assemble(lib))
    assert [r["verdict"] for r in rows] == ["ok", "not-proven"]
    assert rows[0]["same_recording"].startswith("yes") and rows[1]["same_recording"].startswith("no: ")
