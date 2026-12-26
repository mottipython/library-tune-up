"""The safety layer every writer goes through: writer lock, journal, tag backup, logged moves, file-count guard.

Nothing here deletes audio. Files leave the library only by a logged move into staging.
"""
from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import mutagen
from mutagen.aac import AAC
from mutagen.id3 import COMM, ID3, TXXX, Frames, TextFrame
from mutagen.mp3 import BitrateMode

from . import __version__

AUDIO = {".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wav", ".wma", ".aac", ".ape", ".wv", ".aiff"}
SIDECARS = (".lrc", ".txt")  # lyrics files that travel with their track
MULTI = {"genre", "musicbrainz_artistid", "musicbrainz_albumartistid"}
KEYS = ("artist", "albumartist", "album", "title", "tracknumber", "discnumber", "discsubtitle", "date", "genre",
        "compilation", "musicbrainz_albumid", "musicbrainz_trackid", "musicbrainz_releasetrackid",
        "musicbrainz_releasegroupid", "musicbrainz_artistid", "musicbrainz_albumartistid")
TSV_FIELDS = ["path", "field", "old", "new", "confidence", "evidence", "note", "approve"]
SHOW = re.compile(r" · ((?:19|20)\d\d-\d\d-\d\d)(?: · |$)")
SUBS = {"/": "-", "\\": "-", "|": "-", '"': "'", "<": "", ">": "", "*": "", "?": ""}
CLEAR = "<clear>"


class TuneupError(Exception):
    pass


# ---------- names and TSV ----------

def clean(s: str, limit: int = 200) -> str:
    """A safe file or folder name: no separators, control or reserved characters, at most `limit` bytes."""
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"\s*:\s*", " - ", s)
    s = "".join(SUBS.get(c, c) for c in s if c >= " " and c != "\x7f")
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s.encode("utf-8", "ignore")[:limit].decode("utf-8", "ignore").strip(" .") or "_"


# Accents on Latin letters, and those left on a space when a spacing accent (the ´ in "Don´t") is decomposed.
ACCENTS = re.compile(r"(?:(?<=[a-z])|(?<![\w\u0300-\u036f]))[\u0300-\u036f]+")
# Emoji and ideograph variation selectors, enclosing marks.
INVISIBLE = re.compile("[\ufe00-\ufe0f\u20d0-\u20f0\U000e0100-\U000e01ef]")


def fold(s: str) -> str:
    """Caseless form without Latin accents or invisible characters; every other script is kept."""
    s = INVISIBLE.sub("", unicodedata.normalize("NFKD", s or "").casefold())
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    return unicodedata.normalize("NFC", ACCENTS.sub("", s))


def words(s: str) -> str:
    """Letters and digits of any script, space separated; a name made only of symbols stays itself."""
    f = fold(s)
    return " ".join("".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in f).split()) or f.strip()


def num(s: str) -> int:
    m = re.match(r"\s*(\d+)", s or "")
    return int(m.group(1)) if m else 0


def name_numbers(name: str) -> tuple[int, int]:
    """(disc or 0, track) of a file name: "2-05 - Song" and "2-05 Song", but not "01-99 Problems", "02-1999" or a date."""
    m = re.match(r"(\d{1,2})-(?=\d{2,3} - )|([1-9])-(?=\d\d[ ._])", name)
    return (int(m[1] or m[2]), num(name[m.end():])) if m else (0, num(name))


def cell(v) -> str:
    return re.sub(r"[\t\r\n]+", " ", str(v))


def parse_tsv(text: str) -> list[dict]:
    lines = text.lstrip("﻿").split("\n")
    header = lines[0].rstrip("\r").split("\t")
    rows = []
    for line in lines[1:]:
        if not line.rstrip("\r"):
            continue
        cells = line.rstrip("\r").split("\t")
        rows.append({k: cells[i] if i < len(cells) else "" for i, k in enumerate(header)})
    return rows


def read_tsv(path) -> list[dict]:
    return parse_tsv(Path(path).read_text(encoding="utf-8"))


def write_tsv(path, rows, fields=TSV_FIELDS) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write("\t".join(fields) + "\n")
        for r in rows:
            f.write("\t".join(cell(r.get(k, "")) for k in fields) + "\n")
    os.replace(tmp, path)
    return path


# ---------- tags ----------

def is_audio(p) -> bool:
    return Path(p).suffix.lower() in AUDIO


def read(path):
    try:
        return mutagen.File(path, easy=True)
    except Exception:
        return None


def text(t, key: str) -> str:
    if t is None or t.tags is None:
        return ""
    try:
        v = t.tags[key]
    except (KeyError, ValueError):
        return ""
    return "; ".join(str(x).strip() for x in v) if v else ""


def values(v) -> list[str]:
    try:
        return [str(x) for x in v]
    except TypeError:  # a picture and the like: enough to tell whether it changed, not to rebuild it
        return [f"<binary {hashlib.sha1(repr(v).encode()).hexdigest()}>"]


def snapshot(t) -> dict:
    if t is None or t.tags is None:
        return {}
    return {k: values(t.tags[k]) for k in sorted(t.tags.keys())}


def can_write(t, key: str) -> bool:
    if t.tags is None:
        return True
    keys = getattr(t.tags, "valid_keys", None) or getattr(type(t.tags), "Get", None)  # EasyID3 / EasyMP4
    if keys is None:
        return True  # Vorbis comments take any key
    return key in keys or any(k.endswith("*") and key.startswith(k[:-1]) for k in keys)


def set_tags(t, changes: dict) -> None:
    if t.tags is None:
        t.add_tags()
    for k, v in changes.items():
        if v in (None, "", CLEAR):
            if k in t.tags:
                del t.tags[k]
        else:
            t.tags[k] = v.split("; ") if k in MULTI else v
    t.save()


def restore(t, snap: dict) -> None:
    if t.tags is None:
        if not snap:
            return
        t.add_tags()
    for k in list(t.tags.keys()):
        if k not in snap:
            del t.tags[k]
    for k, v in snap.items():
        if k in t.tags and values(t.tags[k]) == v:
            continue  # writing the strings back would turn a WMA picture into text
        kind = k.partition(":")[0]
        if v and v[0].startswith(("<binary ", "[binary data (")) or \
                isinstance(t.tags, ID3) and not issubclass(Frames.get(kind, object), TextFrame):
            print(f"cannot restore {k}, no full copy was saved: {t.filename}")
        elif isinstance(t.tags, ID3):  # WAV and AIFF have no easy tags
            rest = k.partition(":")[2]
            desc, _, lang = rest.rpartition(":")
            t.tags[k] = COMM(encoding=3, desc=desc, lang=lang, text=v) if kind == "COMM" else \
                TXXX(encoding=3, desc=rest, text=v) if kind == "TXXX" else Frames[kind](encoding=3, text=v)
        else:
            t.tags[k] = v
    t.save()


def track_name(t, path: Path) -> str:
    """'NN - Title.ext', or 'D-NN - Title.ext' when the album has more than one disc."""
    title = text(t, "title").split("; ")[0] or re.sub(r"^[\d\s._-]+", "", path.stem) or "Untitled"
    disc = text(t, "discnumber")
    multi = num(disc.partition("/")[2]) > 1 or bool(re.match(r"^\d+-\d+ - ", path.name))
    pre = f"{num(disc) or 1}-{num(text(t, 'tracknumber')):02d}" if multi else f"{num(text(t, 'tracknumber')):02d}"
    return f"{pre} - {clean(title, 150)}{path.suffix}"


# ---------- library scan ----------

@dataclass
class Track:
    path: Path
    rel: str
    tags: dict = field(default_factory=dict)
    length: float = 0.0
    kbps: int = 0


def walk_audio(root, skip=()):
    root = Path(root)
    if not root.is_dir():
        return
    skip = {os.path.abspath(s) for s in skip if s}
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and os.path.abspath(os.path.join(d, x)) not in skip)
        for f in sorted(files):
            if is_audio(f):
                yield Path(d, f)


def count_audio(root, skip=()) -> int:
    return sum(1 for _ in walk_audio(root, skip))


def scan(cfg, folders=None):
    """-> (tracks, unreadable relative paths)."""
    if folders:
        paths = [p for d in folders for p in sorted(Path(d).iterdir()) if is_audio(p)]
    else:
        paths = walk_audio(cfg.music_dir, [cfg.staging_dir])
    tracks, bad = [], []
    for p in paths:
        rel = rel_to(p, cfg.music_dir)
        t = read(p)
        if t is None:
            bad.append(rel)
            continue
        info = getattr(t, "info", None)
        tracks.append(Track(p, rel, {k: text(t, k) for k in KEYS},
                            float(getattr(info, "length", 0) or 0), int(getattr(info, "bitrate", 0) or 0) // 1000))
    return tracks, bad


def is_sidecar(p) -> bool:
    p = Path(p)
    return p.suffix.lower() in SIDECARS and any(p.with_suffix(e).exists() for e in AUDIO)


def rel_to(p, root) -> str:
    try:
        return Path(p).relative_to(root).as_posix()
    except ValueError:
        return str(p)


def inside(p, root) -> bool:
    try:
        Path(os.path.abspath(p)).relative_to(os.path.abspath(root))
        return True
    except ValueError:
        return False


def library_path(cfg, p) -> Path:
    """Absolute, spelled the way music_dir is: in a library reached by a symlink the shell reports the real folder."""
    for resolve_links in (os.path.abspath, os.path.realpath):
        full, root = resolve_links(p), resolve_links(cfg.music_dir)
        if inside(full, root):
            return Path(cfg.music_dir, os.path.relpath(full, root))
    return Path(os.path.abspath(p))


def album_dirs(cfg):
    return sorted({p.parent for p in walk_audio(cfg.music_dir, [cfg.staging_dir])})


def prune(dirs, root) -> None:
    """Remove folders left empty by moves (never files)."""
    root = os.path.abspath(root)
    for d in sorted({os.path.abspath(x) for x in dirs}, key=len, reverse=True):
        while d != root and d.startswith(root + os.sep):
            try:
                os.rmdir(d)
            except OSError:
                break
            d = os.path.dirname(d)


def sha1(path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def decode(path) -> tuple[str, float]:
    """(MD5 of the decoded audio, seconds that really decode), or ("", 0.0). Counts samples (asetpts), because the
    header of a cut-off file still claims the full length and timestamps jump over damage in the middle."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostats", "-progress", "pipe:2", "-i", str(path), "-map", "0:a:0",
                        "-af", "asetpts=N/SR/TB", "-c:a", "pcm_s32le", "-f", "md5", "-"], capture_output=True, text=True)
    times = re.findall(r"^out_time_us=(\d+)", r.stderr, re.M)
    if r.returncode or not times or not int(times[-1]):
        return "", 0.0
    return r.stdout.strip().removeprefix("MD5="), int(times[-1]) / 1e6


def counted_length(t) -> float:
    """Seconds of audio the header counts, or 0 when it has only an estimate (raw AAC, MP3 without a Xing header)."""
    info = getattr(t, "info", None)
    if isinstance(t, AAC) or getattr(info, "bitrate_mode", None) == BitrateMode.UNKNOWN:
        return 0.0
    return float(getattr(info, "length", 0) or 0)


def audio_md5(path) -> str:
    """MD5 of the decoded audio, so two copies with different tags still compare equal. "" for a file that does not
    decode to its full length: two damaged files can share the little that is left."""
    md5, seconds = decode(path)
    return md5 if counted_length(read(path)) - seconds <= 1 else ""


def fingerprint(path):
    """(duration, chromaprint) via fpcalc, or None."""
    if not shutil.which("fpcalc"):
        return None
    r = subprocess.run(["fpcalc", "-json", str(path)], capture_output=True, text=True, timeout=120)
    try:
        d = json.loads(r.stdout)
        return float(d["duration"]), d["fingerprint"]
    except (ValueError, KeyError):
        return None


# ---------- manifest ----------

def load_manifest(work_dir) -> dict:
    mp, f = {}, Path(work_dir) / "manifest.tsv"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                mp[parts[1]] = parts[2]
    return mp


def resolve(path, mp) -> Path:
    """Follow logged moves until the file exists: old proposal paths keep working after renames."""
    p, seen = str(path), set()
    while not os.path.exists(p) and p in mp and p not in seen:
        seen.add(p)
        p = mp[p]
    return Path(p)


# ---------- lock, journal, guard ----------

@contextlib.contextmanager
def lock(path):
    f = open(path, "a+")
    try:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        raise TuneupError(f"another tuneup command is writing to the library (lock {path}); wait for it") from None
    try:
        yield
    finally:
        f.close()


def _append(path, line: str) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


class Run:
    """One journaled write session: work_dir/journal/<id>/ holds everything needed to reverse it."""

    def __init__(self, cfg, kind: str, command: str = ""):
        base = cfg.work_dir / "journal"
        base.mkdir(parents=True, exist_ok=True)
        stamp, n = time.strftime("%Y%m%d-%H%M%S"), 0
        while True:
            self.id = f"{stamp}-{kind}" + (f"-{n}" if n else "")
            self.dir = base / self.id
            try:
                self.dir.mkdir()
                break
            except FileExistsError:
                n += 1
        self.cfg, self.kind, self.command = cfg, kind, command
        self.touched: dict[str, None] = {}
        self.moves = self.writes = 0
        self.net = 0  # audio files this run moved into (+) or out of (-) the library, i.e. to/from staging

    def backup(self, path) -> None:
        key = str(path)
        if key in self.touched:
            return
        _append(self.dir / "tags.jsonl", json.dumps({"path": key, "tags": snapshot(read(path))}, ensure_ascii=False) + "\n")
        self.touched[key] = None

    def write_tags(self, path, changes: dict) -> None:
        t = read(path)
        if t is None:
            raise TuneupError(f"cannot read tags: {path}")
        self.backup(path)
        set_tags(t, changes)
        self.writes += 1

    def move(self, old, new) -> Path:
        old, new = Path(old), Path(new)
        if old == new:
            return new
        if new.exists():
            raise TuneupError(f"refusing to overwrite {new}")
        new.parent.mkdir(parents=True, exist_ok=True)
        _append(self.dir / "moves.tsv", f"{old}\t{new}\n")
        _append(self.cfg.work_dir / "manifest.tsv", f"{self.id}\t{old}\t{new}\n")
        try:
            os.rename(old, new)
        except OSError as e:
            if e.errno == errno.EXDEV:
                raise TuneupError("staging_dir must be on the same filesystem as music_dir") from e
            raise
        self.moves += 1
        if is_audio(old):
            self.net += self.in_library(new) - self.in_library(old)
        if str(old) in self.touched:
            self.touched[str(new)] = None
        if is_audio(old):
            for ext in SIDECARS:
                side = old.with_suffix(ext)
                if side.exists() and not new.with_suffix(ext).exists():
                    self.move(side, new.with_suffix(ext))
        return new

    def in_library(self, p) -> bool:
        return inside(p, self.cfg.music_dir) and not inside(p, self.cfg.staging_dir)

    def stage(self, path, bucket: str) -> Path:
        path = Path(path)
        rel = rel_to(path, self.cfg.music_dir) if inside(path, self.cfg.music_dir) else path.name
        return self.move(path, free_name(self.cfg.staging_dir / bucket / rel))

    def created(self, path) -> None:
        _append(self.dir / "created.tsv", f"{path}\n")

    def close(self) -> None:
        """Record each touched file's state after the run, so undo can tell if anything changed since."""
        with open(self.dir / "after.jsonl", "w", encoding="utf-8") as f:
            for p in self.touched:
                if os.path.exists(p) and is_audio(p):
                    f.write(json.dumps({"path": p, "tags": snapshot(read(p))}, ensure_ascii=False) + "\n")
            for p in read_lines(self.dir / "created.tsv"):
                if os.path.exists(p):
                    f.write(json.dumps({"path": p, "sha1": sha1(p)}) + "\n")


def read_lines(path) -> list[str]:
    path = Path(path)
    return [x for x in path.read_text(encoding="utf-8").splitlines() if x] if path.exists() else []


def free_name(path) -> Path:
    path = base = Path(path)
    n = 2
    while path.exists():
        path = base.with_name(f"{base.stem} ({n}){base.suffix}")
        n += 1
    return path


def counts(cfg) -> tuple[int, int]:
    return count_audio(cfg.music_dir, [cfg.staging_dir]), count_audio(cfg.staging_dir)


@contextlib.contextmanager
def writer(cfg, kind: str, command: str = ""):
    """Lock, journal and count-check one write session. Raises if the library lost or gained audio files."""
    cfg.work_dir.mkdir(parents=True, exist_ok=True)
    with lock(cfg.work_dir / ".writer.lock"):
        before = counts(cfg)
        run = Run(cfg, kind, command)
        info = {"id": run.id, "kind": kind, "command": command, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                "started_ns": time.time_ns(), "completed": False}
        (run.dir / "run.json").write_text(json.dumps(info, indent=1))
        ok = False
        try:
            yield run
            ok = True
        finally:
            run.close()
            after = counts(cfg)
            info |= {"finished": time.strftime("%Y-%m-%d %H:%M:%S"), "completed": ok, "moves": run.moves,
                     "tag_writes": run.writes, "audio_before": before, "audio_after": after, "audio_staged_net": run.net}
            (run.dir / "run.json").write_text(json.dumps(info, indent=1))
            if after[0] != before[0] + run.net or sum(after) < sum(before):
                raise TuneupError(f"audio file count changed unexpectedly (library {before[0]} -> {after[0]}, expected "
                                  f"{before[0] + run.net}; staging {before[1]} -> {after[1]}). Stopped. "
                                  f"Inspect, then: tuneup undo {run.id} --yes")


def rename_many(run: Run, plan) -> dict:
    """Rename within folders in two passes, so swapped names never collide. Returns {old: final}."""
    plan = [(Path(o), Path(n)) for o, n in plan if Path(o) != Path(n)]
    tmp = [run.move(o, o.with_name(f"~tuneup~ {o.name}")) for o, _ in plan]
    return {o: run.move(t, free_name(n)) for (o, n), t in zip(plan, tmp)}


# ---------- network ----------

_last_call: dict[str, float] = {}
GAPS = {"musicbrainz.org": 1.1, "coverartarchive.org": 0.5, "acoustid.org": 0.34}


def user_agent(cfg) -> str:
    contact = getattr(cfg, "musicbrainz_contact", "")
    return f"library-tune-up/{__version__} ( {contact} )" if contact else f"library-tune-up/{__version__}"


def http(cfg, url: str, *, raw=False, data=None, headers=None, method=None):
    """GET/POST with a polite per-host rate limit and retry on 429/503. None on failure or 404."""
    host = urllib.parse.urlparse(url).hostname or ""
    if host.endswith("musicbrainz.org") and not getattr(cfg, "musicbrainz_contact", ""):
        raise TuneupError("MusicBrainz needs a contact in the User-Agent: set musicbrainz_contact in tuneup.toml")
    gap = next((g for h, g in GAPS.items() if host.endswith(h)), 0.25)
    hdrs = {"User-Agent": user_agent(cfg), "Accept": "application/json"} | (headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    for attempt in range(5):
        wait = gap - (time.monotonic() - _last_call.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read()
            return body if raw else (json.loads(body) if body else None)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503):
                return None
        except (urllib.error.URLError, TimeoutError, ValueError):
            pass
        time.sleep(3 * (attempt + 1))
    return None


def notify(cfg, title: str, msg: str) -> bool:
    """Phone alert through ntfy, if ntfy_url is set. Never raises."""
    if not getattr(cfg, "ntfy_url", ""):
        return False
    try:
        req = urllib.request.Request(cfg.ntfy_url, data=msg.encode(), headers={"Title": title, "Tags": "musical_note"})
        urllib.request.urlopen(req, timeout=10).close()
        return True
    except (OSError, ValueError):
        return False


# ---------- status file for the status page ----------

def edit_status(cfg, change) -> None:
    """Read work_dir/status.json, let `change` modify the dict, write it back atomically."""
    f = cfg.work_dir / "status.json"
    try:
        s = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    for k in ("jobs", "next", "done"):
        s.setdefault(k, {} if k == "jobs" else [])
    change(s)
    s["updated"] = time.time()
    cfg.work_dir.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def status(cfg, job: str, done: int = 0, total: int = 0, detail: str = "", finished: str | None = None) -> None:
    """Report progress of a job; `finished` moves it to the done list with that line."""
    def change(s):
        if finished is None:
            s["jobs"][job] = {"done": done, "total": total, "detail": detail, "updated": time.time()}
        else:
            s["jobs"].pop(job, None)
            s["done"] = [finished] + s["done"][:39]
    edit_status(cfg, change)
