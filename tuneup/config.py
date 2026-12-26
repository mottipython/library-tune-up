"""tuneup.toml: where the library, work files and staging live, plus optional services."""
from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .core import TuneupError

LYRICS_SKIP = r"\b(jam|drums|space|tuning|banter|crowd|intro|outro|set ?break|encore break|silence|interview)\b"


@dataclass
class Config:
    music_dir: Path
    work_dir: Path
    staging_dir: Path
    quality_floor_kbps: int = 256
    musicbrainz_contact: str = ""
    acoustid_key_env: str = "ACOUSTID_KEY"
    ntfy_url: str = ""
    status_port: int = 8778
    navidrome_db: Path | None = None
    navidrome_container: str = ""
    slskd_url: str = ""
    slskd_api_key_env: str = "SLSKD_API_KEY"
    slskd_downloads: Path | None = None
    slskd_max_users: int = 12
    backup_remote: str = ""
    backup_crypt_remote: str = ""
    backup_secrets: list[Path] = field(default_factory=list)
    photo_skip: list[str] = field(default_factory=lambda: ["Various Artists"])
    photo_aliases: dict = field(default_factory=dict)
    lyrics_skip_titles: str = LYRICS_SKIP
    lyrics_skip_artists: list[str] = field(default_factory=list)
    path: Path | None = None

    @property
    def acoustid_key(self) -> str:
        return os.environ.get(self.acoustid_key_env, "")

    @property
    def slskd_api_key(self) -> str:
        return os.environ.get(self.slskd_api_key_env, "")


def config_path(path=None) -> Path:
    return Path(path or os.environ.get("TUNEUP_CONFIG") or "tuneup.toml")


def _p(value, base: Path) -> Path:
    p = Path(os.path.expanduser(str(value)))
    return p if p.is_absolute() else (base / p).resolve()


def load(path=None) -> Config:
    path = config_path(path)
    if not path.exists():
        raise TuneupError(f"no config at {path}: run `tuneup setup` (or copy tuneup.example.toml to tuneup.toml)")
    try:
        d = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise TuneupError(f"{path}: {e}") from e
    if not d.get("music_dir"):
        raise TuneupError(f"{path}: music_dir is required")
    base = path.resolve().parent
    nd, ss, bk = d.get("navidrome", {}), d.get("soulseek", {}), d.get("backup", {})
    ap, ly = d.get("artist_photos", {}), d.get("lyrics", {})
    music = _p(d["music_dir"], base)
    work = _p(d.get("work_dir", "tuneup-work"), base)
    return Config(
        music_dir=music,
        work_dir=work,
        staging_dir=_p(d.get("staging_dir", music.parent / "tuneup-staging"), base),
        quality_floor_kbps=int(d.get("quality_floor_kbps", 256)),
        musicbrainz_contact=d.get("musicbrainz_contact", ""),
        acoustid_key_env=d.get("acoustid_key_env", "ACOUSTID_KEY"),
        ntfy_url=d.get("ntfy_url", ""),
        status_port=int(d.get("status_port", 8778)),
        navidrome_db=_p(nd["db"], base) if nd.get("db") else None,
        navidrome_container=nd.get("container", ""),
        slskd_url=ss.get("url", "").rstrip("/"),
        slskd_api_key_env=ss.get("api_key_env", "SLSKD_API_KEY"),
        slskd_downloads=_p(ss["downloads_dir"], base) if ss.get("downloads_dir") else None,
        slskd_max_users=int(ss.get("max_users", 12)),
        backup_remote=bk.get("remote", ""),
        backup_crypt_remote=bk.get("crypt_remote", ""),
        backup_secrets=[_p(x, base) for x in bk.get("secrets", [])],
        photo_skip=list(ap.get("skip", ["Various Artists"])),
        photo_aliases=dict(ap.get("aliases", {})),
        lyrics_skip_titles=ly.get("skip_titles", LYRICS_SKIP),
        lyrics_skip_artists=list(ly.get("skip_artists", [])),
        path=path,
    )


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, dict):
        return "{" + ", ".join(f"{toml_value(str(k))} = {toml_value(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False).replace("\x7f", "\\u007f")  # a JSON string is a TOML string


def toml_key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else toml_value(k)


def dump(values: dict) -> str:
    """Write a tuneup.toml from a flat dict; keys like 'navidrome.db' go into tables."""
    top, tables = [], {}
    for k, v in values.items():
        if v in ("", None, []):
            continue
        if "." in k:
            t, key = k.split(".", 1)
            tables.setdefault(t, []).append(f"{toml_key(key)} = {toml_value(v)}")
        else:
            top.append(f"{toml_key(k)} = {toml_value(v)}")
    out = ["# Written by `tuneup setup`. See tuneup.example.toml for every option.", *top]
    for t, lines in tables.items():
        out += ["", f"[{toml_key(t)}]", *lines]
    return "\n".join(out) + "\n"
