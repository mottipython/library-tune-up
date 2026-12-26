"""Folder layout Artist/Album/NN - Title.ext: plan (read-only), apply (journaled), undo via `tuneup undo`."""
from __future__ import annotations

import os
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import core

PLAN_FIELDS = ["old", "new", "note"]


def plan(cfg, out=None) -> Path:
    root = cfg.music_dir
    recs, other, rows, taken = [], [], [], {}
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and not core.inside(Path(d, x), cfg.staging_dir))
        for fn in sorted(files):
            p = Path(d, fn)
            if not core.is_audio(p):
                if not core.is_sidecar(p):  # sidecars move with their track
                    other.append(p)
                continue
            t = core.read(p)
            if t is None:
                rows.append((p, p, "SKIP unreadable"))
                taken[str(p).lower()] = p
                continue
            g = lambda k: core.text(t, k).split("; ")[0]
            top = p.relative_to(root).parts[0] if p.parent != root else ""
            aa, ar = g("albumartist"), g("artist")
            comp = g("compilation").lower() in ("1", "true", "yes") or aa.lower() == "various artists"
            artist = "Various Artists" if comp else (aa or ar or top or "Unknown Artist")
            disc, track, in_name = g("discnumber"), core.num(g("tracknumber")), core.name_numbers(fn)
            recs.append({"p": p, "src": p.parent, "artist": core.clean(artist), "album": g("album") or p.parent.name,
                         "disc": core.num(disc) or (0 if track else in_name[0]), "dt": core.num(disc.partition("/")[2]),
                         "track": track or in_name[1], "title": g("title"),
                         "noart": not (aa or ar or comp)})
    canon = {}
    for r in recs:  # same name in different letter case -> one folder; different spellings stay apart
        r["artist"] = canon.setdefault(r["artist"].casefold(), r["artist"])
        m = core.SHOW.search(r["album"])
        album = r["album"][m.start() + 3:] if m else r["album"]  # "Band · date · Venue" -> "date · Venue" under Band/
        r["album"] = canon.setdefault((r["artist"].casefold(), core.clean(album).casefold()), core.clean(album))
    groups = defaultdict(list)
    for r in recs:
        groups[(r["artist"], r["album"])].append(r)
    for rs in groups.values():
        multi = len({r["disc"] for r in rs if r["disc"]}) > 1 or any(r["dt"] > 1 for r in rs)
        srcs = sorted({r["src"] for r in rs})
        seen = defaultdict(set)
        for r in rs:
            seen[r["track"]].add(r["src"])
        if not multi and not any(r["disc"] for r in rs) and len(srcs) > 1 and any(len(v) > 1 for v in seen.values()):
            multi = True
            for r in rs:
                r["disc"] = srcs.index(r["src"]) + 1
        for r in rs:
            r["multi"] = multi

    def place(old, ddir, name, note=""):
        stem, ext = os.path.splitext(name)
        owner = taken.get(str(ddir / name).lower())
        n, cand = 1, name
        while str(ddir / cand).lower() in taken:
            n += 1
            cand = f"{stem} ({n}){ext}"
        taken[str(ddir / cand).lower()] = old
        if owner:
            note = "; ".join(filter(None, [note, f"name taken by {core.rel_to(owner, root)}"]))
        rows.append((old, ddir / cand, note))

    dest = defaultdict(Counter)
    for r in sorted(recs, key=lambda r: r["p"]):
        ddir = root / r["artist"] / r["album"]
        title = core.clean(r["title"] or re.sub(r"^[\d\s._-]+", "", r["p"].stem) or "Untitled", 150)
        pre = f"{r['disc'] or 1}-{r['track']:02d}" if r["multi"] else f"{r['track']:02d}"
        place(r["p"], ddir, f"{pre} - {title}{r['p'].suffix}", "no artist tag, used the folder" if r["noart"] else "")
        dest[r["src"]][ddir] += 1
    for p in sorted(other):
        if p.parent in dest:
            place(p, max(sorted(dest[p.parent]), key=dest[p.parent].get), core.clean(p.name))
        else:
            rows.append((p, p, "KEEP no audio in folder"))
    out = Path(out or cfg.work_dir / "reorg_plan.tsv")
    core.write_tsv(out, [{"old": core.rel_to(o, root), "new": core.rel_to(n, root), "note": note} for o, n, note in rows],
                   PLAN_FIELDS)
    summary(cfg, rows, out.with_suffix(".md"))
    moves = sum(1 for o, n, _ in rows if o != n)
    print(f"{len(rows)} files, {moves} moves -> {out}\nsummary: {out.with_suffix('.md')}")
    return out


def summary(cfg, rows, path: Path) -> None:
    rel = lambda p: core.rel_to(p, cfg.music_dir)
    moves = [r for r in rows if r[0] != r[1]]
    taken = [r for r in rows if "name taken" in r[2]]
    skip = [r for r in rows if r[2].startswith("SKIP")]
    sample = random.Random(1).sample(moves, min(25, len(moves)))
    lines = ["# Reorg plan", "", f"- files: {len(rows)}, moves: {len(moves)}",
             f"- artist folders after: {len({rel(n).split('/')[0] for _, n, _ in moves})}", "", "## Sample moves", ""]
    lines += [f"- `{rel(o)}`\n  -> `{rel(n)}`" for o, n, _ in sample]
    lines += ["", f"## Name collisions, kept as ' (2)' ({len(taken)})", ""] + [f"- `{rel(o)}` -> `{rel(n)}`" for o, n, _ in taken]
    lines += ["", f"## Skipped ({len(skip)})", ""] + [f"- `{rel(o)}` {c}" for o, _, c in skip]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def apply(cfg, plan_file) -> None:
    rows = [r for r in core.read_tsv(plan_file) if r["old"] != r["new"] and not r["note"].startswith(("SKIP", "KEEP"))]
    done = skipped = 0
    with core.writer(cfg, "reorg", f"reorg apply {plan_file}") as run:
        for i, r in enumerate(rows, 1):
            old, new = cfg.music_dir / r["old"], cfg.music_dir / r["new"]
            if not (core.inside(old, cfg.music_dir) and core.inside(new, cfg.music_dir)):
                raise core.TuneupError(f"plan row leaves music_dir: {r}")
            if not old.exists() or new.exists():
                skipped += 1
                print(f"skip (source gone or target exists): {r['old']}")
                continue
            run.move(old, new)
            done += 1
            if i % 200 == 0:
                core.status(cfg, "reorg", i, len(rows))
        core.prune({(cfg.music_dir / r["old"]).parent for r in rows}, cfg.music_dir)
    core.status(cfg, "reorg", finished=f"reorg: {done} files moved")
    print(f"moved {done}, skipped {skipped}. Undo: tuneup undo {run.id}")
