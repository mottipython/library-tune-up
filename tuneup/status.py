"""`tuneup status`: a local page (127.0.0.1 only) that renders work_dir/status.json."""
from __future__ import annotations

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

from . import core

SAMPLE = {
    "tracks": 4210,
    "jobs": {"soulseek downloads": {"done": 23, "total": 90, "detail": "9 peers busy"},
             "lyrics": {"done": 1500, "total": 2600, "detail": "Some Band/Some Album/04 - A Song.flac"},
             "artist photos": {"done": 140, "total": 212, "detail": "Some Band"},
             "embed covers": {"done": 300, "total": 300, "detail": "finished"}},
    "next": ["Genres for the tracks without one", "Soulseek retry pass for albums not found",
             "Covers for 12 live shows (prompts written, waiting for images)"],
    "done": ["reorg: 2,750 files moved", "live plan: 60 shows proposed", "apply live-names.tsv: 980 files",
             "dupnums: 9 albums renumbered", "merge-shows: 31 tracks merged", "replaygain: 310 albums", "backup 2026-01-01: ok"],
}


def page(demo=None) -> str:
    html = resources.files("tuneup").joinpath("data/status.html").read_text(encoding="utf-8")
    return html.replace("const DEMO = null;", f"const DEMO = {json.dumps(demo)};") if demo else html


def snapshot(cfg) -> dict:
    try:
        s = json.loads((cfg.work_dir / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    try:
        s["tracks"] = json.loads((cfg.work_dir / "audit.json").read_text())["tracks"]
    except (OSError, ValueError, KeyError):
        pass
    if cfg.navidrome_db and cfg.navidrome_db.exists():
        try:
            db = sqlite3.connect(cfg.navidrome_db.resolve().as_uri() + "?mode=ro", uri=True)
            s["tracks"] = db.execute("select count(*) from media_file where missing=0").fetchone()[0]
            db.close()
        except sqlite3.Error:
            pass
    return s


def serve(cfg) -> None:
    html = page().encode()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] == "/status.json":
                body, ctype = json.dumps(snapshot(cfg)).encode(), "application/json"
            elif self.path in ("/", "/index.html"):
                body, ctype = html, "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", cfg.status_port), H)
    print(f"status page: http://127.0.0.1:{cfg.status_port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def note(cfg, line: str, done=False) -> None:
    """Add a line to the page's 'next' list, or (done=True) move it to 'done'. For agents: `tuneup note`."""
    def change(s):
        if line in s["next"]:
            s["next"].remove(line)
        if done:
            s["done"] = [line] + s["done"][:39]
        else:
            s["next"].append(line)
    core.edit_status(cfg, change)
