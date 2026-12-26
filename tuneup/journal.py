"""`tuneup history` and `tuneup undo`: reverse journaled runs. Dry run unless --yes."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from . import core

CHANGES = ("tags.jsonl", "moves.tsv", "created.tsv", "art.tsv", "gain.jsonl")


def runs(cfg) -> list[dict]:
    """All journaled runs, oldest first."""
    out = []
    for d in (cfg.work_dir / "journal").glob("*"):
        info = {"id": d.name, "kind": "?", "dir": d}
        try:
            info |= json.loads((d / "run.json").read_text())
        except (OSError, ValueError):
            pass
        info["dir"] = d
        out.append(info)
    return sorted(out, key=started)


def started(r: dict) -> tuple:
    """Sort key: the second in the run id, then the exact time. Older journals have none: they were closed in order."""
    end = r["dir"] / "after.jsonl"
    exact = r.get("started_ns") or (end if end.exists() else r["dir"]).stat().st_mtime_ns
    return r["id"][:15], exact, r["id"]


def history(cfg) -> None:
    rs = runs(cfg)
    if not rs:
        print("no runs yet")
    for r in rs:
        state = f"undone by {r['undone_by']}" if r.get("undone_by") else ("" if r.get("completed", True) else "INTERRUPTED")
        state = state or ("" if any((r["dir"] / name).exists() for name in CHANGES) else "nothing changed")
        print(f"{r['id']:40} {r.get('moves', 0):5} moves {r.get('tag_writes', 0):5} tag writes  {state}")


def undoable(cfg) -> list[dict]:
    """Runs that changed something (dry runs did not) and are not undone yet."""
    return [r for r in runs(cfg) if r["kind"] != "undo" and not r.get("undone_by")
            and any((r["dir"] / name).exists() for name in CHANGES)]


def jsonl(path) -> list[dict]:
    return [json.loads(x) for x in core.read_lines(path)]


def moves(d: Path) -> list[tuple[Path, Path]]:
    return [tuple(map(Path, x.split("\t"))) for x in core.read_lines(d / "moves.tsv")]


def moved_on(cfg, d: Path) -> dict[Path, Path]:
    """Files a swap brought in from staging that a later run moved: {where the swap put it: where it is now}."""
    at = {new: new for old, new in moves(d) if core.is_audio(new) and core.inside(old, cfg.staging_dir)
          and not core.inside(new, cfg.staging_dir)}
    rows = [x.split("\t") for x in core.read_lines(cfg.work_dir / "manifest.tsv")] if at else []
    last = max((i for i, r in enumerate(rows) if r[0] == d.name), default=len(rows))
    for _, old, new, *_ in rows[last + 1:]:
        if Path(old) in at:
            at[Path(new)] = at.pop(Path(old))
    return {put: now for now, put in at.items() if now != put and now.exists()}


def changed_since(cfg, d: Path) -> list[str]:
    """Files the run touched that differ from how the run left them."""
    mp, out = core.load_manifest(cfg.work_dir), [f"moved since: {p} -> {now}" for p, now in moved_on(cfg, d).items()]
    for rec in jsonl(d / "after.jsonl"):
        p = core.resolve(rec["path"], mp)
        if not p.exists():
            out.append(f"gone: {rec['path']}")
        elif "sha1" in rec and core.sha1(p) != rec["sha1"]:
            out.append(f"edited since: {p}")
        elif "tags" in rec and core.snapshot(core.read(p)) != rec["tags"]:
            out.append(f"tags changed since: {p}")
    return out


def actions(cfg, d: Path) -> list[str]:
    lines = [f"{p}: remove (created by this run)" for p in reversed(core.read_lines(d / "created.tsv")) if os.path.exists(p)]
    lines += [f"{p}: restore embedded pictures" for p in dict.fromkeys(x.split("\t")[0] for x in core.read_lines(d / "art.tsv"))]
    lines += [f"{n} -> {o}" for o, n in (x.split("\t") for x in reversed(core.read_lines(d / "moves.tsv")))]
    lines += [f"{rec['path']}: restore tags" for rec in jsonl(d / "tags.jsonl")]
    return lines


def undo_one(cfg, r: dict, force: bool) -> None:
    d = r["dir"]
    problems = changed_since(cfg, d)
    if problems and not force:
        raise core.TuneupError(f"{r['id']}: files changed after that run, so undoing it could lose later edits:\n  "
                               + "\n  ".join(problems[:30]) + "\nUndo the later runs first, or pass --force.")
    from .embed import restore_art
    from .replaygain import restore_gain
    keep = moved_on(cfg, d)
    stay = {p.with_suffix("") for p in keep}
    for p, now in keep.items():
        print(f"warning: left alone, a later run moved it: {now}. The original stays in {cfg.staging_dir}")
    with core.writer(cfg, "undo", f"undo {r['id']}") as run:
        for p in reversed(core.read_lines(d / "created.tsv")):
            p = Path(p)
            if not p.exists():
                continue
            if core.is_audio(p):
                run.stage(p, f"undone/{r['id']}")
            else:
                rel = core.rel_to(p, cfg.music_dir) if core.inside(p, cfg.music_dir) else p.name
                keep = core.free_name(run.dir / "removed" / rel)
                keep.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, keep)
                p.unlink()
        restore_art(run, d)
        for old, new in reversed(moves(d)):
            if stay & {old.with_suffix(""), new.with_suffix("")}:
                continue
            if not new.exists():
                print(f"skip (not there any more): {new}")
                continue
            if old.exists():
                run.stage(old, f"in-the-way/{r['id']}")
            run.move(new, old)
        mp = core.load_manifest(cfg.work_dir)
        for rec in jsonl(d / "tags.jsonl"):
            p = core.resolve(rec["path"], mp)
            t = core.read(p) if p.exists() else None
            if t is None:
                print(f"skip tags (missing): {rec['path']}")
                continue
            run.backup(p)
            core.restore(t, rec["tags"])
            run.writes += 1
        restore_gain(run, d)
        core.prune([Path(x.split("\t")[1]).parent for x in core.read_lines(d / "moves.tsv")], cfg.music_dir)
    info = json.loads((d / "run.json").read_text()) if (d / "run.json").exists() else {"id": r["id"]}
    info["undone_by"] = run.id
    (d / "run.json").write_text(json.dumps(info, indent=1))
    print(f"undid {r['id']} (journal of the undo: {run.id})")


def undo(cfg, target=None, last=False, all_runs=False, yes=False, force=False) -> None:
    pool = undoable(cfg)
    if all_runs:
        todo = list(reversed(pool))
    elif last:
        todo = pool[-1:]
    else:
        todo = [r for r in runs(cfg) if r["id"] == target or str(r["dir"]) == str(target)]
        if todo and todo[0].get("undone_by"):
            raise core.TuneupError(f"{target} was already undone by {todo[0]['undone_by']}")
    if not todo:
        raise core.TuneupError("nothing to undo" if (last or all_runs) else f"no run {target!r}; see `tuneup history`")
    for r in todo:
        if not yes:
            acts = actions(cfg, r["dir"])
            print(f"== {r['id']} ({len(acts)} actions)")
            for a in acts[:200]:
                print("  " + a)
            if len(acts) > 200:
                print(f"  ... {len(acts) - 200} more")
            if r is todo[0]:
                for p in changed_since(cfg, r["dir"]):
                    print("  BLOCKED " + p)
            continue
        undo_one(cfg, r, force)
    if not yes:
        print("\nDry run: nothing changed. Add --yes to do it.")
