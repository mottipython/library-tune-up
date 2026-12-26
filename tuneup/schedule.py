"""`tuneup schedule`: nightly backup, daily backup watchdog, weekly audit check, alerts on failure.

Linux: systemd --user units (shown first, installed only after a yes). Failures of any tuneup unit trigger
tuneup-notify-failure@ (a phone alert via ntfy, skipped when ntfy_url is unset). macOS and Windows get
the equivalent instructions printed instead.
"""
from __future__ import annotations

import getpass
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from . import core

PREFIX = "tuneup-"


def unit_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"


def argv(cfg, *args) -> list[str]:
    return [sys.executable, "-m", "tuneup", "--config", str(Path(cfg.path or "tuneup.toml").resolve()), *args]


def systemd_word(p: str) -> str:
    if p == "%i":
        return p
    escaped = p.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{escaped}"' if re.search(r"""[\s"';\\]""", p) else escaped


def command(cfg, *args) -> str:
    program, *rest = map(systemd_word, argv(cfg, *args))
    return " ".join([program.replace("$$", "$"), *rest])  # systemd expands no variables in the program path


def service(desc, cmd, extra=""):
    return (f"[Unit]\nDescription=Library tune-up: {desc}\nAfter=network-online.target\n"
            f"OnFailure={PREFIX}notify-failure@%N.service\n\n[Service]\nType=oneshot\nExecStart={cmd}\n"
            f"Nice=10\nIOSchedulingClass=idle\n{extra}")


def timer(desc, when):
    return (f"[Unit]\nDescription=Library tune-up: {desc}\n\n[Timer]\nOnCalendar={when}\nPersistent=true\n\n"
            "[Install]\nWantedBy=timers.target\n")


def units(cfg) -> dict[str, str]:
    u = {
        f"{PREFIX}notify-failure@.service": "[Unit]\nDescription=Library tune-up: alert for failed %i\n\n[Service]\n"
                                            f"Type=oneshot\nExecStart={command(cfg, 'notify-failure', '%i')}\n",
        f"{PREFIX}audit.service": service("weekly audit check (fails when problems grow or audio disappears)",
                                          command(cfg, "audit", "--check")),
        f"{PREFIX}audit.timer": timer("weekly audit", "Sun 10:00"),
    }
    if cfg.backup_remote:
        u[f"{PREFIX}backup.service"] = service("offsite backup", command(cfg, "backup"))
        u[f"{PREFIX}backup.timer"] = timer("nightly offsite backup", "*-*-* 04:30")
        u[f"{PREFIX}backup-watchdog.service"] = service("backup watchdog (fails when no clean backup in 36 h)",
                                                        command(cfg, "backup", "--check"))
        u[f"{PREFIX}backup-watchdog.timer"] = timer("daily backup watchdog", "*-*-* 09:00")
    return u


def timers(u) -> list[str]:
    return [n for n in u if n.endswith(".timer")]


def lingering(run=subprocess.run) -> bool:
    if not shutil.which("loginctl"):
        return True
    r = run(["loginctl", "show-user", getpass.getuser(), "-p", "Linger", "--value"], capture_output=True, text=True)
    return r.stdout.strip() == "yes"


def install(cfg, dry_run=False, assume_yes=False, inp=input, run=subprocess.run, system=platform.system, where=None) -> int:
    if system() != "Linux":
        print(other_os(cfg, system()))
        return 0
    u, where = units(cfg), where or unit_dir()
    for name, text in u.items():
        print(f"# {where / name}\n{text}")
    if not cfg.ntfy_url:
        print("note: ntfy_url is not set, so failures are only visible in `journalctl --user -u 'tuneup-*'`.")
    if dry_run:
        print("Dry run: nothing written.")
        return 0
    from .setup import offer, yes
    if not assume_yes and not yes(f"Install these {len(u)} units into {where} and start the timers?", inp):
        print("Nothing installed.")
        return 0
    where.mkdir(parents=True, exist_ok=True)
    for name, text in u.items():
        (where / name).write_text(text, encoding="utf-8")
    for cmd in (["daemon-reload"], ["enable", "--now", *timers(u)]):
        if run(["systemctl", "--user", *cmd]).returncode:
            raise core.TuneupError(f"`systemctl --user {' '.join(cmd)}` failed: the timers are not running")
    print("Installed. Check with: tuneup schedule status. Accept today's audit as normal with: tuneup audit --accept")
    if not lingering(run):
        print("Timers only run while you are logged in. To run them while logged out:")
        offer(["sudo", "loginctl", "enable-linger", getpass.getuser()], not assume_yes, inp, run)
    return 0


def remove(cfg, run=subprocess.run, system=platform.system, where=None) -> int:
    if system() != "Linux":
        print("Remove the launchd job / scheduled task you created by hand (see `tuneup schedule install`).")
        return 0
    where = where or unit_dir()
    ours = sorted(p for p in where.glob(f"{PREFIX}*") if p.is_file())
    run(["systemctl", "--user", "disable", "--now", *[p.name for p in ours if p.suffix == ".timer"]])
    for p in ours:
        p.unlink()
        print(f"removed {p}")
    run(["systemctl", "--user", "daemon-reload"])
    return 0


def status(cfg, run=subprocess.run) -> int:
    return run(["systemctl", "--user", "list-timers", "--all", f"{PREFIX}*"]).returncode


def notify_failure(cfg, unit: str, run=subprocess.run) -> int:
    tail = ""
    if shutil.which("journalctl"):
        tail = run(["journalctl", "--user", "-u", unit, "-n", "8", "--no-pager", "-o", "cat"],
                   capture_output=True, text=True).stdout
    core.notify(cfg, f"{unit} failed", f"{platform.node()}: {unit} failed.\n" + "\n".join(x[:160] for x in tail.splitlines()))
    return 0


def other_os(cfg, name: str) -> str:
    words = argv(cfg, "backup")
    backup, audit = (subprocess.list2cmdline(argv(cfg, *a)) for a in (["backup"], ["audit", "--check"]))
    if name == "Darwin":
        return f"""On macOS use launchd. Save as ~/Library/LaunchAgents/io.github.mottipython.tuneup-backup.plist:

<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>io.github.mottipython.tuneup-backup</string>
  <key>ProgramArguments</key><array>{''.join(f'<string>{escape(a)}</string>' for a in words)}</array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>4</integer><key>Minute</key><integer>30</integer></dict>
</dict></plist>

then: launchctl load ~/Library/LaunchAgents/io.github.mottipython.tuneup-backup.plist
Make a second one for the weekly audit check ({audit}) with Weekday 0, Hour 10.
Alerts: the commands exit non-zero on problems; add `|| curl -d "failed" <your ntfy url>` in a wrapper script if wanted."""
    return f"""On Windows use Task Scheduler (run in a terminal):

schtasks /Create /TN "tuneup-backup" /SC DAILY /ST 04:30 /TR "{backup.replace('"', "'")}"
schtasks /Create /TN "tuneup-audit" /SC WEEKLY /D SUN /ST 10:00 /TR "{audit.replace('"', "'")}"

Remove them with: schtasks /Delete /TN tuneup-backup  (and tuneup-audit)."""
