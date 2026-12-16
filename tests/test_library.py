import json
import os

import pytest
from conftest import needs_ffmpeg, state

from tuneup import audit, core, dupnums, journal, proposals, reorg

pytestmark = needs_ffmpeg


def fill(path, **new_by_field):
    rows = core.read_tsv(path)
    for r in rows:
        if r["field"] in new_by_field and r["path"] in new_by_field[r["field"]]:
            r["new"] = new_by_field[r["field"]][r["path"]]
            r["approve"] = "y"
    core.write_tsv(path, rows)


def test_audit_finds_the_mess(lib):
    rep = audit.run(lib, quiet=True)
    F = rep["findings"]
    assert rep["tracks"] == 7
    assert "the band" in F["artist all lowercase"]
    assert any("track_01" in x for x in F["title missing or junk (numbers, extension, underscores)"])
    assert any("Some Album" in x for x in F["duplicate track numbers in one album"])
    assert any("below the quality floor" in k for k in F)
    assert (lib.work_dir / "audit.json").exists()


def test_apply_renames_logs_and_undo_restores(lib):
    before = state(lib)
    tsv = proposals.propose(lib, "titles")
    fill(tsv, title={"the band/greatest/track_01.mp3": "Song One"})
    assert proposals.apply(lib, tsv) == 1
    new = lib.music_dir / "the band/greatest/01 - Song One.mp3"
    assert new.exists() and core.text(core.read(new), "title") == "Song One"
    assert "track_01.mp3" in (lib.work_dir / "manifest.tsv").read_text()
    run = journal.undoable(lib)[-1]["id"]
    journal.undo(lib, run, yes=True)
    assert state(lib) == before


def test_apply_refuses_when_old_no_longer_matches(lib):
    tsv = proposals.propose(lib, "titles")
    fill(tsv, title={"the band/greatest/track_01.mp3": "Song One"})
    p = lib.music_dir / "the band/greatest/track_01.mp3"
    core.set_tags(core.read(p), {"title": "Changed Meanwhile"})
    snap = state(lib)
    with pytest.raises(core.TuneupError, match="refusing"):
        proposals.apply(lib, tsv)
    assert state(lib) == snap
    assert not (lib.work_dir / "journal").exists()


def test_unapproved_rows_are_ignored(lib):
    tsv = proposals.propose(lib, "titles")
    rows = core.read_tsv(tsv)
    rows[0]["new"] = "Something"
    core.write_tsv(tsv, rows)
    assert proposals.apply(lib, tsv) == 0


def test_reorg_plan_apply_undo(lib):
    before = state(lib)
    plan = reorg.plan(lib)
    reorg.apply(lib, plan)
    after = state(lib)
    assert "the band/Greatest/02 - Song Two.mp3" in after
    assert "Jam Band/Hampton 97/01 - Intro.mp3" in after
    assert "Other Artist/Some Album/02 - Closing.lrc" in after
    assert sum(core.is_audio(k) for k in after) == sum(core.is_audio(k) for k in before)
    journal.undo(lib, last=True, yes=True)
    assert state(lib) == before


def test_dupnums_moves_proven_copy_to_second_copies(lib):
    dupnums.run(lib, [lib.music_dir / "Other Artist/Some Album"])
    files = {p.name: core.read(p) for p in (lib.music_dir / "Other Artist/Some Album").iterdir() if core.is_audio(p)}
    assert len(files) == 3
    copy = [t for t in files.values() if core.text(t, "discsubtitle") == "Second copies"]
    assert len(copy) == 1 and core.text(copy[0], "discnumber") == "2/2"
    assert core.count_audio(lib.music_dir) == 7


def test_dupnums_ignores_similar_names(lib, tones):
    from conftest import put
    d = lib.music_dir / "Live/2001-01-01 Somewhere"
    put(tones, lib.music_dir, "Live/2001-01-01 Somewhere/01 - Jam.mp3", "a", title="Jam", tracknumber="1")
    put(tones, lib.music_dir, "Live/2001-01-01 Somewhere/01 - Jam (2).mp3", "b", title="Jam", tracknumber="1")
    dupnums.run(lib, [d])
    subs = [core.text(core.read(p), "discsubtitle") for p in d.iterdir()]
    assert "Second copies" not in subs  # same name, different audio: both stay on the show


def test_undo_all_restores_original_library(lib):
    before = state(lib)
    tsv = proposals.propose(lib, "titles")
    fill(tsv, title={"the band/greatest/track_01.mp3": "Song One"})
    proposals.apply(lib, tsv)
    dupnums.run(lib, [lib.music_dir / "Other Artist/Some Album"])
    reorg.apply(lib, reorg.plan(lib))
    assert state(lib) != before
    journal.undo(lib, all_runs=True)  # dry run changes nothing
    assert len(journal.undoable(lib)) == 3
    journal.undo(lib, all_runs=True, yes=True)
    assert state(lib) == before
    assert journal.undoable(lib) == []


def test_undo_refuses_when_changed_after_run(lib):
    tsv = proposals.propose(lib, "titles")
    fill(tsv, title={"the band/greatest/track_01.mp3": "Song One"})
    proposals.apply(lib, tsv)
    p = lib.music_dir / "the band/greatest/01 - Song One.mp3"
    core.set_tags(core.read(p), {"genre": "Rock"})
    with pytest.raises(core.TuneupError, match="changed after"):
        journal.undo(lib, last=True, yes=True)
    journal.undo(lib, last=True, yes=True, force=True)
    assert (lib.music_dir / "the band/greatest/track_01.mp3").exists()


def test_writer_detects_lost_audio(lib):
    victim = lib.music_dir / "the band/greatest/track_01.mp3"
    with pytest.raises(core.TuneupError, match="count changed"):
        with core.writer(lib, "test"):
            os.remove(victim)


def test_one_writer_at_a_time(lib):
    with core.writer(lib, "first"):
        with pytest.raises(core.TuneupError, match="another tuneup"):
            with core.writer(lib, "second"):
                pass


def test_move_never_overwrites(lib):
    a = lib.music_dir / "the band/greatest/track_01.mp3"
    b = lib.music_dir / "the band/greatest/02 song two.mp3"
    with core.writer(lib, "t") as run, pytest.raises(core.TuneupError, match="overwrite"):
        run.move(a, b)


def test_no_code_path_deletes_audio():
    """The only unlinks: undo removing non-audio files a run created itself, and removing tuneup's own unit files."""
    import pathlib
    import re
    src = pathlib.Path(core.__file__).parent
    hits = [(f.name, line.strip()) for f in src.glob("*.py") for line in f.read_text().splitlines()
            if re.search(r"\b(unlink|os\.remove|rmtree|shutil\.move)\(", line)]
    assert sorted(hits) == [("journal.py", "p.unlink()"), ("schedule.py", "p.unlink()")]


def test_status_file(lib):
    core.status(lib, "job", 3, 10, "working")
    core.status(lib, "job", finished="job done")
    s = json.loads((lib.work_dir / "status.json").read_text())
    assert s["jobs"] == {} and s["done"][0] == "job done"
