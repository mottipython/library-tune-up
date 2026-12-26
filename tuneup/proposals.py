"""Proposal TSVs: the tool writes skeletons with evidence, an agent fills the judgment columns,
the human approves rows, `apply` writes them (checking `old` still matches) with a backup and journal."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from . import core
from .audit import JUNK_TITLE, UNKNOWN, albums_of, norm_name

APPROVED = {"y", "yes", "x", "1", "true", "ok", "approved"}
# "2-05 - Song" and "2-05 Song", but not "01-99 Problems", "02-1999" or a date
DISC_PREFIX = re.compile(r"^(?:\d{1,2}-(?=\d{2,3} - )|[1-9]-(?=\d\d[ ._]))")
RANK = {"": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}


def row(t, field, new="", confidence="", evidence="", note=""):
    return {"path": t.rel, "field": field, "old": t.tags.get(field, ""), "new": new,
            "confidence": confidence, "evidence": evidence, "note": note, "approve": ""}


def facts(t) -> str:
    return f"file={t.path.name}; dur={t.length:.0f}s; album={t.tags['album']}"


def p_titles(cfg, tracks):
    for t in tracks:
        title = t.tags["title"]
        if not title or JUNK_TITLE.search(title):
            yield row(t, "title", evidence=facts(t), note="missing or junk title")
        elif t.path.suffix.lower() == ".mp3" and 28 <= len(title) <= 30:
            yield row(t, "title", evidence=facts(t), note="maybe cut at the ID3v1 30-character limit")


def p_numbers_years(cfg, tracks):
    for (aa, al), ts in albums_of(tracks).items():
        for t in ts:
            if not core.num(t.tags["tracknumber"]):
                n = core.num(DISC_PREFIX.sub("", t.path.name))
                yield row(t, "tracknumber", str(n) if n else "", "LOW" if n else "", facts(t), "number from file name" if n else "")
        if not any(t.tags["date"] for t in ts):
            for t in ts:
                yield row(t, "date", evidence=facts(t), note="album has no year: original release year (see playbooks/years.md)")


def p_casing(cfg, tracks):
    spell = defaultdict(lambda: defaultdict(int))
    for t in tracks:
        spell[norm_name(t.tags["artist"])][t.tags["artist"]] += 1
    for t in tracks:
        variants = spell[norm_name(t.tags["artist"])]
        for k in ("artist", "albumartist", "album"):
            v = t.tags[k]
            letters = re.sub(r"[^A-Za-z]", "", v)
            if len(letters) > 3 and (v == v.lower() or v == v.upper()):
                yield row(t, k, evidence=facts(t), note="all lower/upper case: use the artist's own styling")
        if len(variants) > 1:
            yield row(t, "artist", evidence="spellings in library: " + " | ".join(f"{s} ({n})" for s, n in variants.items()),
                      note="same artist spelled differently")


JUNK_GENRE = {"", "other", "unknown", "misc", "none", "genre", "untitled"}


def junk_genre(g: str) -> bool:
    return g.lower() in JUNK_GENRE or g.isdigit()


def majority(tracks):
    """-> (genre, count, total) of the most common real genre among tracks, or None."""
    from collections import Counter
    c = Counter(t.tags["genre"] for t in tracks if not junk_genre(t.tags["genre"]))
    if not c:
        return None
    g, n = c.most_common(1)[0]
    return g, n, len(tracks)


def p_genres(cfg, tracks):
    """Empty or junk genres; prefilled from the album's majority, else the artist's (agent checks the rest)."""
    by_artist = defaultdict(list)
    for t in tracks:
        by_artist[t.tags["albumartist"] or t.tags["artist"]].append(t)
    for (aa, _), ts in albums_of(tracks).items():
        album_vote, artist_vote = majority(ts), majority(by_artist[aa])
        for t in ts:
            if not junk_genre(t.tags["genre"]):
                continue
            if album_vote:
                g, n, m = album_vote
                yield row(t, "genre", g, "MEDIUM", f"album majority: {g} ({n} of {m} tracks)", "")
            elif artist_vote:
                g, n, m = artist_vote
                yield row(t, "genre", g, "LOW", f"artist majority: {g} ({n} of {m} tracks by {aa})", "check: other albums")
            else:
                yield row(t, "genre", evidence=facts(t), note="no genre in album or artist: see playbooks/genres.md")


def p_mb_ids(cfg, tracks):
    for t in tracks:
        if not t.tags["musicbrainz_albumid"] and not core.SHOW.search(t.tags["album"]):
            yield row(t, "musicbrainz_albumid", evidence=facts(t), note="or run `tuneup mb lookup` to propose these")


def p_live_names(cfg, tracks):
    from .live import show_date
    for t in tracks:
        if core.SHOW.search(t.tags["album"]):
            continue
        date = show_date(t.path.parent.name) or show_date(t.tags["album"])
        if date:
            band = t.tags["albumartist"] or t.tags["artist"] or t.path.parent.parent.name
            yield row(t, "album", f"{band} · {date} · ", "", facts(t), "add 'Venue, City' (or run `tuneup live plan`)")


def p_sets(cfg, tracks):
    for (aa, al), ts in albums_of(tracks).items():
        if core.SHOW.search(al) and len({core.num(t.tags["discnumber"]) or 1 for t in ts}) == 1 and len(ts) > 8:
            for t in sorted(ts, key=lambda t: core.num(t.tags["tracknumber"])):
                yield row(t, "discnumber", evidence=f"track {t.tags['tracknumber']}: {t.tags['title']} ({t.length:.0f}s)",
                          note="set number, e.g. 2/3 (see playbooks/sets.md)")
                yield row(t, "discsubtitle", evidence=t.tags["title"], note="Set I / Set II / Encore")


def p_mystery(cfg, tracks):
    from .mb import acoustid_lookup
    for t in tracks:
        if UNKNOWN.match(t.tags["artist"]) or UNKNOWN.match(t.tags["title"]) or UNKNOWN.match(t.tags["album"]):
            ev = facts(t)
            hit = acoustid_lookup(cfg, t.path) if cfg.acoustid_key else ""
            for k in ("artist", "title", "album"):
                yield row(t, k, evidence=ev + (f"; acoustid: {hit}" if hit else ""), note="identify (playbooks/mystery-tracks.md)")


def p_duplicates(cfg, tracks):
    """Copies of the same audio in one folder: proven by decoded-audio hash, never by name."""
    by_dir = defaultdict(list)
    for t in tracks:
        by_dir[t.path.parent].append(t)
    for ts in by_dir.values():
        ts.sort(key=lambda t: t.length)
        cands = {id(a): a for a, b in zip(ts, ts[1:]) if abs(a.length - b.length) <= 1}
        cands |= {id(b): b for a, b in zip(ts, ts[1:]) if abs(a.length - b.length) <= 1}
        groups = defaultdict(list)
        for t in cands.values():
            md5 = core.audio_md5(t.path)
            if md5:
                groups[md5].append(t)
        last = max(core.num(t.tags["discnumber"]) or 1 for t in ts)
        for md5, g in groups.items():
            g.sort(key=lambda t: (bool(re.search(r" \(\d+\)\.\w+$", t.path.name)), t.path.name))
            for t in g[1:]:
                ev = f"identical decoded audio to {g[0].path.name} (md5 {md5[:12]})"
                yield row(t, "discnumber", str(last + 1), "HIGH", ev, "second copy: own last disc, never removed")
                yield row(t, "discsubtitle", "Second copies", "HIGH", ev, "")


KINDS = {"titles": p_titles, "numbers-years": p_numbers_years, "casing": p_casing, "genres": p_genres,
         "mb-ids": p_mb_ids, "live-names": p_live_names, "sets": p_sets, "mystery-tracks": p_mystery,
         "duplicates": p_duplicates}


def proposal_path(cfg, kind: str) -> Path:
    d = cfg.work_dir / "proposals"
    n, p = 1, d / f"{kind}.tsv"
    while p.exists():
        n += 1
        p = d / f"{kind}-{n}.tsv"
    return p


def propose(cfg, kind: str) -> Path | None:
    if kind not in KINDS:
        raise core.TuneupError(f"unknown kind {kind}; one of: {', '.join(KINDS)}")
    tracks, _ = core.scan(cfg)
    rows = list(KINDS[kind](cfg, tracks))
    if not rows:
        print(f"{kind}: nothing to propose")
        return None
    out = core.write_tsv(proposal_path(cfg, kind), rows)
    print(f"{kind}: {len(rows)} rows -> {out}")
    return out


def approve(cfg, tsv, confidence=None, field=None) -> int:
    """Mark rows approved. Only run this with the filter the human asked for."""
    rows, n = core.read_tsv(tsv), 0
    for r in rows:
        if (r.get("new") or "new" not in r) and (not confidence or r.get("confidence", "").upper() == confidence.upper()) \
                and (not field or r.get("field") == field):
            r["approve"] = "y"
            n += 1
    fields = list(rows[0]) if rows else core.TSV_FIELDS
    core.write_tsv(tsv, rows, fields if "approve" in fields else fields + ["approve"])
    print(f"approved {n} rows in {tsv}")
    return n


def plan_changes(cfg, rows, min_confidence=None):
    """-> ({path: {field: new}}, problems). Rows need approve=y, a new value, and an `old` that still matches."""
    mp = core.load_manifest(cfg.work_dir)
    todo, problems, cache = defaultdict(dict), [], {}
    for i, r in enumerate(rows, start=2):
        new, field = r.get("new", ""), r.get("field", "")
        if r.get("approve", "").strip().lower() not in APPROVED or not new or new == r.get("old", ""):
            continue
        if min_confidence and RANK.get(r.get("confidence", "").upper(), 0) < RANK[min_confidence]:
            continue
        if not field or field == "path":
            problems.append(f"line {i}: bad field {field!r}")
            continue
        path = core.resolve(cfg.music_dir / r["path"], mp)
        if not core.inside(path, cfg.music_dir):
            problems.append(f"line {i}: {r['path']} is outside music_dir")
            continue
        if path not in cache:
            cache[path] = core.read(path) if path.exists() else None
        t = cache[path]
        if t is None:
            problems.append(f"line {i}: missing or unreadable {r['path']}")
            continue
        cur = core.text(t, field)
        if cur == (new if new != core.CLEAR else ""):
            continue  # already applied (e.g. an interrupted run being re-run)
        if cur != r.get("old", ""):
            problems.append(f"line {i}: {r['path']} {field} is now {cur!r}, the TSV says old={r.get('old', '')!r}")
        elif not core.can_write(t, field):
            problems.append(f"line {i}: {path.suffix} files cannot hold the tag {field!r}")
        elif todo[path].get(field, new) != new:
            problems.append(f"line {i}: two different new values for {field} of {r['path']}")
        else:
            todo[path][field] = new
    return dict(todo), problems


def apply(cfg, tsv, min_confidence=None, dry_run=False, kind="apply") -> int:
    todo, problems = plan_changes(cfg, core.read_tsv(tsv), min_confidence)
    if problems:
        raise core.TuneupError("refusing to apply, nothing was written:\n  " + "\n  ".join(problems[:50])
                               + (f"\n  ... {len(problems) - 50} more" if len(problems) > 50 else ""))
    for p, ch in todo.items():
        print(("would set " if dry_run else "set ") + ", ".join(f"{k}={v!r}" for k, v in ch.items()) + "  "
              + core.rel_to(p, cfg.music_dir))
    if dry_run or not todo:
        print(f"{len(todo)} files" + (" (dry run)" if dry_run else ""))
        return len(todo)
    with core.writer(cfg, kind, f"apply {tsv}") as run:
        renames = []
        for n, (p, ch) in enumerate(todo.items(), 1):
            run.write_tags(p, ch)
            if ch.keys() & {"title", "tracknumber", "discnumber"}:
                renames.append((p, p.with_name(core.track_name(core.read(p), p))))
            if n % 50 == 0:
                core.status(cfg, f"apply {Path(tsv).name}", n, len(todo))
        core.rename_many(run, renames)
    core.status(cfg, f"apply {Path(tsv).name}", finished=f"{Path(tsv).name}: {len(todo)} files, {len(renames)} renamed")
    print(f"{len(todo)} files written, {len(renames)} renamed. Journal: {run.id}")
    return len(todo)
