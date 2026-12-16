"""Property tests (fuzzing) for the two parsers that see untrusted input: TSV files and file names."""
import os

from hypothesis import given, settings
from hypothesis import strategies as st

from tuneup import core

settings.register_profile("long", max_examples=5000)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))

cells = st.text(alphabet=st.characters(blacklist_characters="\t\r\n", blacklist_categories=("Cs",)), max_size=40)


@given(st.text(max_size=300), st.integers(min_value=1, max_value=255))
def test_clean_is_a_safe_name(s, limit):
    out = core.clean(s, limit)
    assert out and out not in (".", "..")
    assert not any(c in out for c in '/\\:*?"<>|')
    assert all(c >= " " and c != "\x7f" for c in out)
    assert len(out.encode()) <= max(limit, 1)
    assert out == out.strip(" .") or out == "_"


@given(st.text(max_size=200))
def test_clean_is_stable(s):
    once = core.clean(s)
    assert core.clean(once) == once


@given(st.lists(st.fixed_dictionaries({k: cells for k in core.TSV_FIELDS}), max_size=20))
def test_tsv_round_trip(rows):
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = core.write_tsv(os.path.join(d, "x.tsv"), rows)
        back = core.read_tsv(p)
    nonempty = [r for r in rows if any(r.values())]
    assert [r for r in back if any(r.values())] == nonempty


@given(st.text(max_size=2000))
def test_parse_tsv_never_crashes(text):
    for r in core.parse_tsv(text):
        assert isinstance(r, dict)


@given(st.text(max_size=100))
def test_cell_never_breaks_a_row(s):
    assert not any(c in core.cell(s) for c in "\t\r\n")
