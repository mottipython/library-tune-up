import pytest
from conftest import needs_ffmpeg, state
from PIL import Image

from tuneup import core, covers, journal, live, proposals, status

pytestmark = needs_ffmpeg


@pytest.mark.parametrize("name,expect", [
    ("1997-11-22 Hampton", ("1997-11-22", None, "Hampton")),
    ("gd1977-05-08 II Barton Hall", ("1977-05-08", 2, "Barton Hall")),
    ("12_31_99 Big Cypress", ("1999-12-31", None, "Big Cypress")),
    ("Greatest Hits", None),
])
def test_folder_parts(name, expect):
    assert live.folder_parts(name) == expect


def test_live_plan_and_apply(lib, monkeypatch):
    monkeypatch.setattr(live, "venue", lambda cfg, band, date: ("Hampton Coliseum, Hampton, VA", "https://example.org/show", []))
    tsv = live.plan(lib)
    proposals.approve(lib, tsv, confidence="HIGH")
    proposals.apply(lib, tsv, kind="live")
    t = core.read(lib.music_dir / "Jam Band/1997-11-22 Hampton/01 Intro.mp3")
    assert core.text(t, "album") == "Jam Band · 1997-11-22 · Hampton Coliseum, Hampton, VA"
    assert core.text(t, "date") == "1997-11-22"


def test_covers_place_and_undo(lib, tmp_path):
    show = lib.music_dir / "Jam Band/1997-11-22 Hampton"
    Image.new("RGB", (40, 40), (1, 2, 3)).save(show / "cover.jpg")
    before = state(lib)
    slugs = tmp_path / "slugs.tsv"
    core.write_tsv(slugs, [{"folder": "Jam Band/1997-11-22 Hampton", "slug": "x", "line1": "Jam Band",
                            "line2": "1997-11-22", "line3": "Hampton Coliseum"}], covers.SLUG_FIELDS)
    imgs = tmp_path / "imgs"
    imgs.mkdir()
    Image.new("RGB", (1200, 800), (90, 40, 140)).save(imgs / "x.png")
    covers.place(lib, slugs, imgs)
    assert Image.open(show / "cover.jpg").size == (1000, 1000)
    journal.undo(lib, last=True, yes=True)
    assert state(lib) == before


def test_apply_is_resumable(lib):
    tsv = proposals.propose(lib, "genres")
    rows = core.read_tsv(tsv)
    for r in rows:
        r["new"], r["approve"] = "Rock", "y"
    core.write_tsv(tsv, rows)
    first = rows[0]["path"]
    core.set_tags(core.read(lib.music_dir / first), {"genre": "Rock"})  # as if an earlier run got this far
    assert proposals.apply(lib, tsv) == len({r["path"] for r in rows}) - 1


def test_status_page_has_no_external_requirements():
    html = status.page(status.SAMPLE)
    assert "prefers-reduced-motion" in html and "const DEMO = {" in html
    assert "<audio" not in html
