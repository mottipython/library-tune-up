"""`tuneup doctor` (check everything, show the exact fix, ask before doing anything) and `tuneup setup` (wizard)."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

from . import config as config_mod
from .core import TuneupError

REPO = "https://github.com/mottipython/library-tune-up"
DEPLOY = Path(__file__).resolve().parents[1] / "deploy"

# tool -> (required, what it unlocks, {package manager: package}, fallback link)
TOOLS = {
    "ffmpeg": (True, "decoding, duplicate checks, Soulseek verification",
               {"dnf": "ffmpeg", "apt": "ffmpeg", "pacman": "ffmpeg", "brew": "ffmpeg", "winget": "Gyan.FFmpeg"},
               "https://ffmpeg.org/download.html"),
    "ffprobe": (True, "reading durations of downloads", {"dnf": "ffmpeg", "apt": "ffmpeg", "pacman": "ffmpeg",
                "brew": "ffmpeg", "winget": "Gyan.FFmpeg"}, "https://ffmpeg.org/download.html"),
    "fpcalc": (False, "acoustic fingerprints: identify mystery tracks, prove duplicates, merge shows held twice, "
                      "swap in Soulseek upgrades",
               {"dnf": "chromaprint-tools", "apt": "libchromaprint-tools", "pacman": "chromaprint", "brew": "chromaprint"},
               "https://acoustid.org/chromaprint"),
    "rsgain": (False, "ReplayGain loudness tags", {"dnf": "rsgain", "apt": "rsgain", "brew": "rsgain"},
               "https://github.com/complexlogic/rsgain/releases"),
    "rclone": (False, "offsite backups", {"dnf": "rclone", "apt": "rclone", "pacman": "rclone", "brew": "rclone",
               "winget": "Rclone.Rclone"}, "https://rclone.org/install/"),
    "docker": (False, "Navidrome rescans, running Navidrome/slskd from deploy/", {}, "https://docs.docker.com/engine/install/"),
}
MANAGERS = [("winget", "Windows"), ("brew", "Darwin"), ("dnf", None), ("apt-get", None), ("pacman", None)]
NOTES = {"dnf": "Fedora's full ffmpeg comes from RPM Fusion (https://rpmfusion.org/Configuration).",
         "apt": "rsgain is packaged from Debian 13 / Ubuntu 24.04; older releases: use the .deb from its releases page."}


def package_manager(which=shutil.which, system=platform.system) -> str | None:
    for cmd, osname in MANAGERS:
        if (osname is None or system() == osname) and which(cmd):
            return "apt" if cmd == "apt-get" else cmd
    return None


def install_command(tool: str, pm: str | None) -> list[str] | None:
    pkg = TOOLS[tool][2].get(pm or "")
    if not pkg:
        return None
    return {"dnf": ["sudo", "dnf", "install", "-y", pkg], "apt": ["sudo", "apt-get", "install", "-y", pkg],
            "pacman": ["sudo", "pacman", "-S", "--needed", pkg], "brew": ["brew", "install", pkg],
            "winget": ["winget", "install", "-e", "--id", pkg]}[pm]


def check_tools(which=shutil.which) -> list[dict]:
    return [{"tool": t, "path": which(t), "required": req, "unlocks": what} for t, (req, what, _, _) in TOOLS.items()]


def check_python() -> list[str]:
    missing = []
    for mod in ("mutagen", "PIL", "numpy"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    return missing


def find_navidrome(run=subprocess.run, which=shutil.which) -> str:
    """Name of a running Navidrome container, or ''."""
    if not which("docker"):
        return ""
    try:
        out = run(["docker", "ps", "--format", "{{.Names}} {{.Image}}"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return next((line.split()[0] for line in out.splitlines() if "navidrome" in line.lower()), "")


def reachable(url: str, headers=None) -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=3):
            return True
    except Exception:
        return False


def same_filesystem(a: Path, b: Path) -> bool:
    def dev(p):
        while not p.exists():
            p = p.parent
        return p.stat().st_dev
    return dev(a) == dev(b)


def ask(question: str, default: str = "", inp=input) -> str:
    try:
        ans = inp(f"{question}" + (f" [{default}]" if default else "") + ": ").strip()
    except EOFError:
        ans = ""
    return ans or default


def yes(question: str, inp=input) -> bool:
    return ask(question + " (y/N)", inp=inp).lower() in ("y", "yes")


def offer(cmd: list[str], interactive: bool, inp=input, run=subprocess.run) -> None:
    """Show the command; run it only after an explicit yes. sudo is never run without asking."""
    print("     fix: " + " ".join(cmd))
    if interactive and yes("     run it now?", inp):
        run(cmd)


def doctor(cfg_path=None, interactive=None, inp=input, run=subprocess.run, which=shutil.which) -> int:
    """Check everything. Returns the number of problems with required pieces."""
    interactive = sys.stdin.isatty() if interactive is None else interactive
    bad = 0
    ok = lambda m: print(f"  ok   {m}")
    warn = lambda m: print(f"  --   {m}")

    print("Python")
    missing = check_python()
    if missing:
        bad += 1
        print(f"  MISSING python modules: {', '.join(missing)}")
        offer([sys.executable, "-m", "pip", "install", "mutagen", "pillow", "numpy"], interactive, inp, run)
    else:
        ok(f"python {platform.python_version()} with mutagen, pillow, numpy")

    print("Tools")
    pm = package_manager(which)
    for t in check_tools(which):
        if t["path"]:
            ok(f"{t['tool']}: {t['path']}")
            continue
        bad += t["required"]
        print(f"  {'MISSING' if t['required'] else 'optional, not found'}: {t['tool']} ({t['unlocks']})")
        cmd = install_command(t["tool"], pm)
        if cmd:
            offer(cmd, interactive, inp, run)
            if pm in NOTES:
                print(f"     note: {NOTES[pm]}")
        else:
            print(f"     get it from {TOOLS[t['tool']][3]}")

    print("Config")
    try:
        cfg = config_mod.load(cfg_path)
    except TuneupError as e:
        print(f"  MISSING {e}")
        return bad + 1
    if cfg.music_dir.is_dir():
        ok(f"music_dir {cfg.music_dir}")
    else:
        bad += 1
        print(f"  MISSING music_dir {cfg.music_dir} does not exist")
    try:
        cfg.work_dir.mkdir(parents=True, exist_ok=True)
        ok(f"work_dir {cfg.work_dir}")
    except OSError as e:
        bad += 1
        print(f"  MISSING work_dir not writable: {e}")
    if cfg.music_dir.is_dir() and not same_filesystem(cfg.music_dir, cfg.staging_dir):
        bad += 1
        print(f"  PROBLEM staging_dir {cfg.staging_dir} is on another disk than music_dir; moves there would fail."
              " Put it next to the music folder.")
    else:
        ok(f"staging_dir {cfg.staging_dir}")
    (ok if cfg.musicbrainz_contact else warn)(
        "musicbrainz_contact " + (cfg.musicbrainz_contact and "set" or "not set: MusicBrainz lookups will refuse to run"))
    (ok if cfg.acoustid_key else warn)(
        f"AcoustID key in ${cfg.acoustid_key_env} " + ("set" if cfg.acoustid_key else
                                                       "not set (optional): get one at https://acoustid.org/new-application"))

    print("Services")
    name = cfg.navidrome_container or find_navidrome(run, which)
    if name:
        ok(f"Navidrome container: {name} (rescan works)")
    else:
        warn("no Navidrome container found (optional). To run one: " + str(DEPLOY / "navidrome/compose.yml"))
    if cfg.navidrome_db:
        (ok if cfg.navidrome_db.exists() else warn)(f"Navidrome DB {cfg.navidrome_db} (read-only, for the status page)")
    if cfg.slskd_url:
        key = {"X-API-Key": cfg.slskd_api_key} if cfg.slskd_api_key else {}
        (ok if reachable(cfg.slskd_url + "/api/v0/application", key) else warn)(f"slskd at {cfg.slskd_url}")
    else:
        warn("Soulseek upgrades off (optional): see deploy/slskd/ and `tuneup setup`")
    if cfg.backup_remote:
        remotes = run(["rclone", "listremotes"], capture_output=True, text=True).stdout if which("rclone") else ""
        r = cfg.backup_remote.split(":")[0] + ":"
        (ok if r in remotes.split() else warn)(f"rclone remote {r}" + ("" if r in remotes.split() else ": run `rclone config`"))
    else:
        warn("backups off (optional): set [backup] remote after `rclone config`")
    if platform.system() == "Linux" and which("systemctl"):
        out = run(["systemctl", "--user", "list-timers", "--all", "tuneup-*"], capture_output=True, text=True).stdout or ""
        (ok if "tuneup-" in out else warn)("scheduled backup/audit" + ("" if "tuneup-" in out else
                                                                       " not set up (optional): tuneup schedule install"))
    print("\n" + ("All required pieces are in place." if not bad else f"{bad} required piece(s) missing; see the fixes above."))
    return bad


def existing(path: Path) -> dict:
    """The current file as dump() takes it: table entries as 'table.key'."""
    out = {}
    for k, v in tomllib.loads(path.read_text(encoding="utf-8")).items():
        out |= {f"{k}.{sub}": x for sub, x in v.items()} if isinstance(v, dict) else {k: v}
    return out


def setup(cfg_path=None, inp=input, run=subprocess.run, which=shutil.which) -> None:
    """Walk a newcomer through everything and write tuneup.toml. Safe to run again."""
    path = config_mod.config_path(cfg_path)
    cur: dict = {}
    if path.exists():
        c = config_mod.load(path)
        cur = {"music_dir": c.music_dir, "work_dir": c.work_dir, "staging_dir": c.staging_dir,
               "musicbrainz_contact": c.musicbrainz_contact, "quality_floor_kbps": c.quality_floor_kbps,
               "ntfy_url": c.ntfy_url, "navidrome.db": c.navidrome_db or "", "navidrome.container": c.navidrome_container,
               "soulseek.url": c.slskd_url, "soulseek.downloads_dir": c.slskd_downloads or "",
               "backup.remote": c.backup_remote, "backup.crypt_remote": c.backup_crypt_remote}
    print(f"Library tune-up setup. Answers go into {path}. Press Enter to keep the value in brackets.\n")
    v = {}
    v["music_dir"] = ask("Music folder", str(cur.get("music_dir", "")), inp)
    music = Path(os.path.expanduser(v["music_dir"]))
    if not music.is_dir():
        print(f"  note: {music} does not exist yet")
    v["work_dir"] = ask("Work folder (proposals, journal, backups; small)", str(cur.get("work_dir", "tuneup-work")), inp)
    v["staging_dir"] = ask("Staging folder for anything taken out of the library (same disk as the music)",
                           str(cur.get("staging_dir", music.parent / "tuneup-staging")), inp)
    print("\nMusicBrainz asks every program to say who runs it. Give an email or a URL of yours;"
          " it is only sent to MusicBrainz in the User-Agent.")
    v["musicbrainz_contact"] = ask("MusicBrainz contact", cur.get("musicbrainz_contact", ""), inp)
    v["quality_floor_kbps"] = int(ask("Quality floor in kbps (files below it are upgrade candidates)",
                                      str(cur.get("quality_floor_kbps", 256)), inp))
    print("\nAcoustID (optional) identifies tracks by sound. Get a free key at https://acoustid.org/new-application"
          " and put it in your shell profile as: export ACOUSTID_KEY=...  (never in tuneup.toml)")
    print("\nPhone alerts (optional): an ntfy topic URL, e.g. https://ntfy.sh/<a long random name you pick>.")
    v["ntfy_url"] = ask("ntfy URL", cur.get("ntfy_url", ""), inp)

    print("\nNavidrome")
    name = find_navidrome(run, which)
    if name:
        print(f"  found a running container: {name}")
    else:
        print(f"  none found. To run one: {DEPLOY / 'navidrome/compose.yml'} (music mounted read-only).")
    v["navidrome.container"] = ask("Navidrome container name (for rescans; empty to skip)",
                                   cur.get("navidrome.container") or name, inp)
    print("  The status page can read Navidrome's database read-only. It is navidrome.db in Navidrome's data folder.")
    v["navidrome.db"] = ask("Path to navidrome.db (empty to skip)", str(cur.get("navidrome.db", "")), inp)

    if cur.get("soulseek.url") or yes("\nDo you want to upgrade low-bitrate tracks through Soulseek (slskd)?", inp):
        print(SOULSEEK_NOTES.format(deploy=DEPLOY / "slskd"))
        v["soulseek.url"] = ask("slskd URL", cur.get("soulseek.url") or "http://127.0.0.1:5030", inp)
        v["soulseek.downloads_dir"] = ask("slskd downloads folder (as seen from this machine)",
                                          str(cur.get("soulseek.downloads_dir", "")), inp)

    if cur.get("backup.remote") or yes("\nSet up offsite backups with rclone?", inp):
        print(BACKUP_NOTES)
        v["backup.remote"] = ask("rclone destination for mirrors (e.g. gdrive:Backups)", cur.get("backup.remote", ""), inp)
        v["backup.crypt_remote"] = ask("encrypted rclone remote for secrets (e.g. gcrypt:)", cur.get("backup.crypt_remote", ""), inp)

    text = config_mod.dump((existing(path) if path.exists() else {}) | v)
    if path.exists() and not yes(f"\nOverwrite {path}?", inp):
        print("Nothing written. This is what it would contain:\n")
        print(text)
        return
    path.write_text(text, encoding="utf-8")
    print(f"\nWrote {path}. Now checking everything:\n")
    doctor(path, inp=inp, run=run, which=which)
    if yes("\nSchedule the nightly backup and the weekly audit check now (shows the units first)?", inp):
        from .schedule import install
        install(config_mod.load(path), inp=inp, run=run)


SOULSEEK_NOTES = """
  - You need your own Soulseek account (slskd creates one on first login with the username/password you choose).
  - Run slskd from {deploy}: compose.yml keeps its web/API port on 127.0.0.1 only, and slskd.yml has tuned limits.
    Bound to localhost the API may run without a key; if you ever expose it, set an API key (see the comments).
  - Open/forward the Soulseek listen port (50300 in the example) on your router, or many peers cannot reach you.
  - Etiquette: share something back (the example shares your music folder read-only) and keep upload slots open.
  - tuneup downloads from at most `max_users` peers at once and retries another peer when one stalls.
  - What you download is your legal responsibility. Only fetch what you are entitled to have.
  - Put the API key (if any) in your environment as SLSKD_API_KEY, never in tuneup.toml."""

BACKUP_NOTES = """
  1. Run `rclone config` and add your cloud remote (e.g. Google Drive as "gdrive").
     For Google Drive, create your own OAuth client ID (https://rclone.org/drive/#making-your-own-client-id):
     the shared default key is heavily rate-limited.
  2. Add a "crypt" remote on top of it (e.g. "gcrypt" -> gdrive:Backups/encrypted) for anything holding secrets.
  3. Save the rclone crypt passwords in your password manager now. Without them the encrypted backup is unreadable.
  4. `tuneup backup --dry-run` shows what would be copied; `tuneup backup` runs it. Changed or deleted files are kept
     on the remote under <name>-old/<date>/."""
