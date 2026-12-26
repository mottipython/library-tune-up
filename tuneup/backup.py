"""Offsite backup with rclone: plain mirrors that keep every changed or deleted file under <name>-old/<date>/,
plus an encrypted (crypt) remote for anything holding secrets. Read-only on the library."""
from __future__ import annotations

import re
import shutil
import sqlite3
import subprocess
import time

from . import core


def join(remote: str, name: str) -> str:
    remote = remote.rstrip("/")
    return remote + name if remote.endswith(":") else f"{remote}/{name}"


def run(cfg, dry_run=False, skip_music=False) -> int:
    if not shutil.which("rclone"):
        raise core.TuneupError("rclone not found: see `tuneup doctor`")
    if not cfg.backup_remote:
        raise core.TuneupError("set [backup] remote in tuneup.toml (run `rclone config` first; see `tuneup setup`)")
    day, log = time.strftime("%Y-%m-%d"), cfg.work_dir / "backup.log"
    opts = ["--transfers", "4", "--checkers", "8", "--fast-list", "--log-file", str(log), "--log-level", "NOTICE"]
    opts += ["--dry-run"] if dry_run else []
    remote = cfg.backup_remote
    fails = []

    def rclone(*args, name):
        print(f"rclone {' '.join(args[:3])}")
        if subprocess.run(["rclone", *args, *opts]).returncode:
            fails.append(name)

    def mirror(src, name, *extra):
        dest = join(remote, name)
        rclone("sync", str(src), dest, "--backup-dir", f"{dest}-old/{day}", *extra, name=name)

    def work_folder_is_real() -> bool:
        """An unmounted drive leaves a fresh work folder, without the journal the backup already has."""
        if any((cfg.work_dir / "journal").glob("*")):
            return True
        r = subprocess.run(["rclone", "lsf", "--max-depth", "1", join(remote, "tuneup-work/journal")], capture_output=True, text=True)
        return r.returncode == 3 or r.returncode == 0 and not r.stdout.strip()  # 3: no such folder on the remote

    if cfg.navidrome_db and cfg.navidrome_db.exists():
        snap = cfg.work_dir / "navidrome-db"
        snap.mkdir(parents=True, exist_ok=True)
        src = sqlite3.connect(cfg.navidrome_db.resolve().as_uri() + "?mode=ro", uri=True)
        with sqlite3.connect(snap / "navidrome.db") as dst:
            src.backup(dst)
        src.close()
    core.status(cfg, "backup", 0, 3, "work folder")
    if work_folder_is_real():
        mirror(cfg.work_dir, "tuneup-work", "--exclude", "soulseek/**")
    else:
        fails.append(f"work folder (no journal in {cfg.work_dir}, and the backup has one or cannot be read: is the drive mounted?)")
    if not skip_music:
        core.status(cfg, "backup", 1, 3, "music (the long one)")
        if next(core.walk_audio(cfg.music_dir), None):
            mirror(cfg.music_dir, cfg.music_dir.name)
        else:  # an unmounted drive looks like an empty library, and a mirror would empty the backup too
            fails.append(f"music (no audio in {cfg.music_dir}: is the drive mounted?)")
    core.status(cfg, "backup", 2, 3, "secrets, encrypted")
    for p in cfg.backup_secrets:
        if not cfg.backup_crypt_remote:
            fails.append(f"{p.name} (no crypt_remote set)")
            continue
        rclone("copy", str(p), join(cfg.backup_crypt_remote, p.name), name=p.name)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"== {time.strftime('%F %T')} done{' (dry run)' if dry_run else ''}; failed: {', '.join(fails) or 'none'}\n")
    core.status(cfg, "backup", finished=f"backup {day}: " + ("ok" if not fails else "FAILED " + ", ".join(fails)))
    if fails:
        core.notify(cfg, "Library backup failed", "Failed: " + ", ".join(fails))
        print("failed:", ", ".join(fails))
        return 1
    print("backup done")
    return 0


CLEAN = re.compile(r"^== (\S+ \S+) done; failed: none$", re.M)


def check(cfg, hours=36) -> int:
    """Watchdog: 1 (with a message) if no clean backup finished in the last `hours`."""
    log = cfg.work_dir / "backup.log"
    runs = CLEAN.findall(log.read_text(encoding="utf-8")) if log.exists() else []
    last = runs[-1] if runs else None
    age = (time.time() - time.mktime(time.strptime(last, "%Y-%m-%d %H:%M:%S"))) / 3600 if last else None
    if age is None or age > hours:
        print(f"backup is stale: last clean run {last or 'never'}")
        return 1
    print(f"backup ok: last clean run {last} ({age:.0f} h ago)")
    return 0
