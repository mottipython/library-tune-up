"""tuneup command line."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from importlib import resources

from . import __version__, core
from .config import load


def build() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="tuneup", description="Careful, reversible music library cleanup.")
    ap.add_argument("--config", help="path to tuneup.toml (default ./tuneup.toml or $TUNEUP_CONFIG)")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    add = lambda name, help_: sub.add_parser(name, help=help_, description=help_)

    add("setup", "guided setup: writes tuneup.toml, then runs doctor")
    p = add("doctor", "check tools, config and services; show the fix for anything missing")
    p.add_argument("--no-input", action="store_true", help="only print fixes, never ask")
    add("init", "create the work folder and its HANDOFF.md")
    p = add("audit", "read-only health report -> work_dir/audit.json")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--accept", action="store_true", help="take the current state as the baseline for --check")
    g.add_argument("--check", action="store_true", help="exit 1 if problems grew past the baseline or audio disappeared")

    from .proposals import KINDS
    p = add("propose", "write a proposal TSV skeleton with evidence columns")
    p.add_argument("kind", choices=list(KINDS))
    p = add("approve", "mark proposal rows approved (only with the filter the human asked for)")
    p.add_argument("tsv")
    p.add_argument("--confidence", help="only rows with this confidence, e.g. HIGH")
    p.add_argument("--field", help="only rows for this tag field")
    p = add("apply", "apply approved rows of a proposal TSV (refuses if any `old` no longer matches)")
    p.add_argument("tsv")
    p.add_argument("--min-confidence", choices=["LOW", "MEDIUM", "HIGH"])
    p.add_argument("--dry-run", action="store_true")

    add("history", "list journaled runs")
    p = add("undo", "reverse runs (dry run unless --yes)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("run", nargs="?", help="run id from `tuneup history`")
    g.add_argument("--last", action="store_true", help="the newest run")
    g.add_argument("--all", action="store_true", help="every run, newest first: back to before the first run")
    p.add_argument("--yes", action="store_true", help="really do it")
    p.add_argument("--force", action="store_true", help="even if files changed after the run")

    p = add("reorg", "folder layout Artist/Album/NN - Title")
    p.add_argument("action", choices=["plan", "apply", "undo"])
    p.add_argument("file", nargs="?", help="plan TSV (apply) or run id (undo)")
    p.add_argument("--yes", action="store_true", help="undo: really do it")
    p = add("live", "live shows -> one album per show")
    p.add_argument("action", choices=["plan", "apply"])
    p.add_argument("tsv", nargs="?")

    p = add("covers", "cover.jpg: fetch real art (default), write image prompts, or place images")
    p.add_argument("action", nargs="?", choices=["fetch", "prompts", "place"], default="fetch")
    p.add_argument("args", nargs="*", help="place: SLUGS.tsv IMAGE_DIR; fetch/prompts: album folders (optional)")
    p.add_argument("--no-generate", action="store_true", help="fetch: no generated poster fallback")
    p.add_argument("--dry-run", action="store_true")
    p = add("embed-covers", "embed cover.jpg into MP3/FLAC files")
    p.add_argument("folders", nargs="*")
    p.add_argument("--dry-run", action="store_true")
    p = add("replaygain", "ReplayGain tags with rsgain")
    p.add_argument("folders", nargs="*")
    p = add("lyrics", "synced lyrics from LRCLIB as .lrc files")
    p.add_argument("folders", nargs="*")
    p.add_argument("--synced-only", action="store_true", help="only .lrc files, no plain .txt lyrics")
    add("artist-photos", "artist.jpg per artist folder (Deezer, then Wikimedia Commons)").add_argument("--dry-run", action="store_true")
    p = add("merge-shows", "merge a show held twice into one album (proven same audio only)")
    p.add_argument("action", choices=["plan", "apply"])
    p.add_argument("tsv", nargs="?")
    p = add("mb", "MusicBrainz IDs + genres")
    p.add_argument("action", choices=["lookup", "apply"])
    p.add_argument("tsv", nargs="?")
    p.add_argument("--dry-run", action="store_true")
    p = add("dupnums", "fix duplicate track numbers; proven copies -> 'Second copies' disc")
    p.add_argument("folders", nargs="*")
    p.add_argument("--dry-run", action="store_true")
    p = add("soulseek", "upgrade low-bitrate tracks via slskd (optional)")
    p.add_argument("action", choices=["find", "run", "verify", "assemble", "swap", "retry"])
    p.add_argument("tsv", nargs="?")
    p.add_argument("--batch", default="", help="batch name from `soulseek retry` (default: the first batch)")
    p.add_argument("--dry-run", action="store_true")
    p = add("backup", "offsite backup with rclone")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--skip-music", action="store_true")
    p.add_argument("--check", action="store_true", help="watchdog: exit 1 if no clean backup in 36 hours")
    p = add("schedule", "nightly backup, backup watchdog and weekly audit (systemd --user on Linux)")
    p.add_argument("action", choices=["install", "remove", "status"])
    p.add_argument("--dry-run", action="store_true", help="install: only print the units")
    p.add_argument("--yes", action="store_true", help="install without asking")
    sub.add_parser("notify-failure").add_argument("unit")  # called by tuneup-notify-failure@.service
    add("status", "serve the status page on 127.0.0.1")
    p = add("note", "add a line to the status page's 'next' list (or --done to tick it off)")
    p.add_argument("line")
    p.add_argument("--done", action="store_true")
    p = add("rescan", "ask Navidrome to rescan")
    p.add_argument("--full", action="store_true")
    return ap


def need(value, what):
    if not value:
        raise core.TuneupError(f"missing argument: {what}")
    return value


def library_paths(cfg, paths) -> list[str]:
    return [str(core.library_path(cfg, p)) for p in paths]


def dispatch(a) -> int:
    if a.cmd == "setup":
        from .setup import setup
        setup(a.config)
        return 0
    if a.cmd == "doctor":
        from .setup import doctor
        return 1 if doctor(a.config, interactive=False if a.no_input else None) else 0
    cfg = load(a.config)
    if a.cmd == "init":
        cfg.work_dir.mkdir(parents=True, exist_ok=True)
        h = cfg.work_dir / "HANDOFF.md"
        if not h.exists():
            h.write_text(resources.files("tuneup").joinpath("data/HANDOFF.md").read_text(encoding="utf-8"), encoding="utf-8")
        print(f"work folder ready: {cfg.work_dir}")
    elif a.cmd == "audit":
        from . import audit
        if a.accept:
            audit.accept(cfg)
        elif a.check:
            return audit.check(cfg)
        else:
            audit.run(cfg)
    elif a.cmd == "propose":
        from .proposals import propose
        propose(cfg, a.kind)
    elif a.cmd == "approve":
        from .proposals import approve
        approve(cfg, a.tsv, a.confidence, a.field)
    elif a.cmd == "apply":
        from .proposals import apply
        apply(cfg, a.tsv, a.min_confidence, a.dry_run)
    elif a.cmd == "history":
        from .journal import history
        history(cfg)
    elif a.cmd == "undo":
        from .journal import undo
        undo(cfg, a.run, a.last, a.all, a.yes, a.force)
    elif a.cmd == "reorg":
        from . import reorg
        if a.action == "plan":
            reorg.plan(cfg, a.file)
        elif a.action == "apply":
            reorg.apply(cfg, need(a.file, "plan TSV"))
        else:
            from .journal import undo
            undo(cfg, need(a.file, "run id from `tuneup history`"), yes=a.yes)
    elif a.cmd == "live":
        from . import live
        if a.action == "plan":
            live.plan(cfg, a.tsv)
        else:
            from .proposals import apply
            apply(cfg, need(a.tsv, "proposal TSV"), kind="live")
    elif a.cmd == "covers":
        from . import covers
        if a.action == "place":
            if len(a.args) != 2:
                raise core.TuneupError("usage: tuneup covers place SLUGS.tsv IMAGE_DIR")
            covers.place(cfg, *a.args, dry_run=a.dry_run)
        elif a.action == "prompts":
            covers.prompts(cfg, library_paths(cfg, a.args))
        else:
            covers.fetch(cfg, library_paths(cfg, a.args), not a.no_generate, a.dry_run)
    elif a.cmd == "embed-covers":
        from .embed import embed
        embed(cfg, library_paths(cfg, a.folders), a.dry_run)
    elif a.cmd == "replaygain":
        from . import replaygain
        replaygain.run(cfg, library_paths(cfg, a.folders))
    elif a.cmd == "lyrics":
        from . import lyrics
        lyrics.run(cfg, library_paths(cfg, a.folders), a.synced_only)
    elif a.cmd == "artist-photos":
        from . import artist_photos
        artist_photos.run(cfg, a.dry_run)
    elif a.cmd == "merge-shows":
        from . import mergeshows
        if a.action == "plan":
            mergeshows.plan(cfg, a.tsv)
        else:
            mergeshows.apply(cfg, need(a.tsv, "proposal TSV"))
    elif a.cmd == "mb":
        if a.action == "lookup":
            from .mb import lookup
            lookup(cfg, a.tsv)
        else:
            from .proposals import apply
            apply(cfg, need(a.tsv, "proposal TSV"), "HIGH", a.dry_run, kind="mb")
    elif a.cmd == "dupnums":
        from . import dupnums
        dupnums.run(cfg, library_paths(cfg, a.folders), a.dry_run)
    elif a.cmd == "soulseek":
        from . import soulseek as ss
        if a.dry_run and a.action != "swap":
            raise core.TuneupError("--dry-run only works with `soulseek swap`")
        if a.action == "swap":
            ss.swap(cfg, need(a.tsv, "swap TSV"), a.dry_run)
        elif a.action == "retry":
            ss.retry(cfg)
        else:
            getattr(ss, a.action)(cfg, a.batch)
    elif a.cmd == "backup":
        from . import backup
        return backup.check(cfg) if a.check else backup.run(cfg, a.dry_run, a.skip_music)
    elif a.cmd == "schedule":
        from . import schedule
        if a.action == "install":
            return schedule.install(cfg, a.dry_run, a.yes)
        return schedule.remove(cfg) if a.action == "remove" else schedule.status(cfg)
    elif a.cmd == "notify-failure":
        from .schedule import notify_failure
        return notify_failure(cfg, a.unit)
    elif a.cmd == "status":
        from . import status
        status.serve(cfg)
    elif a.cmd == "note":
        from .status import note
        note(cfg, a.line, a.done)
    elif a.cmd == "rescan":
        if not cfg.navidrome_container or not shutil.which("docker"):
            print("No Navidrome container configured (or no docker). Rescan from Navidrome's web UI instead.")
            return 1
        cmd = ["docker", "exec", cfg.navidrome_container, "/app/navidrome", "scan"] + (["--full"] if a.full else [])
        return subprocess.run(cmd).returncode
    return 0


def main(argv=None) -> int:
    a = build().parse_args(argv)
    try:
        return dispatch(a) or 0
    except core.TuneupError as e:
        print(f"tuneup: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted: everything done so far is in the journal (tuneup history)", file=sys.stderr)
        return 130
