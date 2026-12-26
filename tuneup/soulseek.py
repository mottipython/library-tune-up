"""Upgrade tracks below the quality floor through slskd (optional).

find    search slskd per album, keep the best candidate folders       (no downloads)
run     download scheduler: at most `max_users` peers, stalled peers replaced, 3 tries per album
verify  each download: decodes, duration matches, FLAC has no lossy-encoder cliff (fake FLAC), same recording
assemble -> proposals/soulseek-swap.tsv with a verdict per track (human approves rows)
swap    approved `ok` rows, once more proven to be the same recording: the new file takes the old one's tags and
        place, the old file goes to staging
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import uuid
from collections import defaultdict
from pathlib import Path

from mutagen import apev2
from mutagen.flac import FLAC
from mutagen.id3 import ID3, ID3NoHeaderError

from . import core
from .mergeshows import same_recording
from .proposals import APPROVED
from .replaygain import gain_tags

SWAP_FIELDS = ["library_path", "new_path", "old_kbps", "format", "quality", "duration_diff", "verdict", "same_recording", "note",
               "approve"]
NO_COPY = {"replaygain_track_gain", "replaygain_track_peak", "replaygain_album_gain", "replaygain_album_peak",
           "encodedby", "length"}


def sdir(cfg, batch="") -> Path:
    """State of one download batch. The first batch lives in work_dir/soulseek, retries in subfolders."""
    d = cfg.work_dir / "soulseek" / batch
    d.mkdir(parents=True, exist_ok=True)
    return d


def load(cfg, name, default, batch=""):
    f = sdir(cfg, batch) / name
    return json.loads(f.read_text()) if f.exists() else default


def save(cfg, name, data, batch="") -> None:
    f = sdir(cfg, batch) / name
    f.with_suffix(".tmp").write_text(json.dumps(data, indent=1, ensure_ascii=False))
    os.replace(f.with_suffix(".tmp"), f)


def api(cfg, method, path, body=None):
    if not cfg.slskd_url:
        raise core.TuneupError("set [soulseek] url in tuneup.toml (see `tuneup setup`)")
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Content-Type": "application/json"} | ({"X-API-Key": cfg.slskd_api_key} if cfg.slskd_api_key else {})
    return core.http(cfg, cfg.slskd_url + "/api/v0" + path, data=data, headers=hdrs, method=method)


def targets(cfg) -> dict:
    """album folder (relative) -> [(rel path, title, duration)] of MP3s below the floor."""
    tracks, _ = core.scan(cfg)
    out = defaultdict(list)
    for t in tracks:
        if t.path.suffix.lower() == ".mp3" and 0 < t.kbps < cfg.quality_floor_kbps:
            out[core.rel_to(t.path.parent, cfg.music_dir)].append((t.rel, t.tags["title"], t.length,
                                                                    t.tags["albumartist"] or t.tags["artist"], t.tags["album"]))
    return dict(out)


def queries(artist, album):
    m = core.SHOW.search(album)
    if m:
        d = m[1]
        return [f"{artist} {d}", f"{artist} {d.replace('-', ' ')}", f"{artist} {d.replace('-', '.')}"], True
    c = re.sub(r"\(.*?\)|\[.*?\]", "", album).strip()
    qs = [f"{artist} {c}", c, f"{artist} {' '.join(c.split()[:2])}"]
    # Soulseek refuses a search without a word of two or more characters that is not an exclusion (-word)
    return list(dict.fromkeys(q.strip() for q in qs if any(len(w) > 1 and w[0] != "-" for w in q.split()))), False


def search(cfg, q, wait=40):
    sid = str(uuid.uuid4())
    api(cfg, "POST", "/searches", {"searchText": q, "id": sid, "searchTimeout": 15000, "filterResponses": True,
                                   "minimumResponseFileCount": 1})
    start = time.time()
    while time.time() - start < wait:
        time.sleep(3)
        if (api(cfg, "GET", f"/searches/{sid}") or {}).get("isComplete"):
            break
    rs = api(cfg, "GET", f"/searches/{sid}/responses")
    api(cfg, "DELETE", f"/searches/{sid}")
    if not isinstance(rs, list):
        raise core.TuneupError(f"slskd search failed for {q!r}: check that slskd is running and logged in")
    return rs


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def base(fn):
    b = os.path.splitext(fn.replace("\\", "/").split("/")[-1])[0]
    return re.sub(r"^(\d+[-.]\s*)?\d+[\s._-]+", "", b)


def title_match(title, fname):
    a, b = norm(title), norm(base(fname))
    if not a or not b:
        return False
    return (len(a) >= 5 and (a in b or b.startswith(a))) or difflib.SequenceMatcher(None, a, b).ratio() > 0.8


def score(cfg, want, resp, live):
    """Candidate folders of one peer: (matched, flacs, folder, user, free slot, speed, queue, {rel: (file, diff)})."""
    tol = 5 if live else 3
    by = defaultdict(list)
    for f in resp.get("files", []):
        ext = os.path.splitext(f["filename"])[1].lower()
        if f.get("size", 0) > 200_000 and (ext == ".flac" or (ext == ".mp3" and (f.get("bitRate") or 0) >= cfg.quality_floor_kbps)):
            by[f["filename"].replace("\\", "/").rsplit("/", 1)[0]].append(f)
    out = []
    for folder, files in by.items():
        m, used = {}, set()
        for rel, title, dur, *_ in want:
            c = [f for f in files if f.get("length") and abs(f["length"] - dur) <= tol and f["filename"] not in used]
            named = [f for f in c if title_match(title, f["filename"])]
            if named or (live and len(c) == 1):
                f = min(named or c, key=lambda f: abs(f["length"] - dur))
                used.add(f["filename"])
                m[rel] = (f, abs(f["length"] - dur))
        if m:
            flac = sum(v[0]["filename"].lower().endswith(".flac") for v in m.values())
            out.append((len(m), flac, folder, resp["username"], resp.get("hasFreeUploadSlot"), resp.get("uploadSpeed", 0),
                        resp.get("queueLength", 0), m))
    return out


def find(cfg, batch="") -> None:
    want = targets(cfg)
    cands, hold = load(cfg, "cands.json", {}, batch), set(load(cfg, "hold.json", [], batch))
    todo = [k for k in sorted(want, key=lambda k: -len(want[k])) if k not in cands and k not in hold]
    failed, in_a_row, again = 0, 0, "tuneup soulseek find" + (f" --batch {batch}" if batch else "")
    for n, k in enumerate(todo, 1):
        core.status(cfg, "soulseek find", n, len(todo), k)
        artist, album = want[k][0][3], want[k][0][4]
        qs, live = queries(artist, album)
        found, tried, error = [], [], None
        for q in qs:
            tried.append(q)
            try:
                responses = search(cfg, q)
            except core.TuneupError as e:
                print(e, flush=True)
                error = e
                continue
            for r in responses:
                found += score(cfg, want[k], r, live)
            found.sort(key=lambda c: (-c[0], -c[1], not c[4], -c[5]))
            if found and found[0][0] >= 0.8 * len(want[k]):
                break
            time.sleep(4)
        if error and not found:  # not saved, so the next find searches this album again
            failed, in_a_row = failed + 1, in_a_row + 1
            if in_a_row == 3 or api(cfg, "GET", "/application") is None:
                raise core.TuneupError(f"{error}; then run `{again}` to go on")
            continue
        in_a_row = 0
        cands[k] = {"tried": tried, "n": len(want[k]), "live": live,
                    "top": [[c[0], c[1], c[2], c[3], c[4], c[5], c[6],
                             {rel: [v[0]["filename"], v[0]["size"], v[1]] for rel, v in c[7].items()}] for c in found[:6]]}
        save(cfg, "cands.json", cands, batch)
        print(k, len(want[k]), [(c[0], c[3]) for c in found[:3]], flush=True)
    core.status(cfg, "soulseek find", finished=f"soulseek find: {len(cands)} albums searched")
    if failed:
        raise core.TuneupError(f"{failed} albums could not be searched; run `{again}` to retry them")


def enqueue(cfg, sched, k, idx, cands):
    top = cands[k]["top"]
    if idx >= len(top):
        return False
    *_, folder, user = top[idx][:4]
    files = {f: s for f, s, _ in top[idx][7].values()}
    api(cfg, "POST", "/transfers/downloads/" + urllib.parse.quote(user), [{"filename": f, "size": s} for f, s in files.items()])
    sched[k] = sched.get(k, {"tries": 0}) | {"idx": idx, "user": user, "folder": folder, "files": list(files),
                                              "status": "queued", "last": time.time(), "bytes": 0}
    sched[k]["tries"] += 1
    print("queued", k, user, len(files), flush=True)
    return True


def run(cfg, batch="", poll=30, stall=600) -> None:
    cands, sched = load(cfg, "cands.json", {}, batch), load(cfg, "sched.json", {}, batch)
    hold = set(load(cfg, "hold.json", [], batch))
    while True:
        status = {}
        for k, e in sched.items():
            if e["status"] != "queued":
                continue
            if e["user"] not in status:
                r = api(cfg, "GET", "/transfers/downloads/" + urllib.parse.quote(e["user"])) or {}
                status[e["user"]] = {f["filename"]: f for d in r.get("directories", []) for f in d.get("files", [])}
            fs = [status[e["user"]].get(f) for f in e["files"]]
            ok = sum(1 for f in fs if f and f["state"] == "Completed, Succeeded")
            bad = sum(1 for f in fs if f and f["state"].startswith("Completed") and f["state"] != "Completed, Succeeded")
            got = sum((f or {}).get("bytesTransferred", 0) for f in fs)
            if got > e["bytes"]:
                e["bytes"], e["last"] = got, time.time()
            if ok == len(fs):
                e["status"] = "done"
            elif ok + bad == len(fs) or time.time() - e["last"] > stall:
                if ok >= 0.7 * len(fs):
                    e["status"] = "done"
                    continue
                for f in fs:
                    if f and not f["state"].startswith("Completed, Succ"):
                        api(cfg, "DELETE", f"/transfers/downloads/{urllib.parse.quote(e['user'])}/{f['id']}")
                nxt = next((i for i in range(e["idx"] + 1, len(cands[k]["top"])) if cands[k]["top"][i][3] != e["user"]), None)
                if e["tries"] >= 3 or nxt is None or not enqueue(cfg, sched, k, nxt, cands):
                    e["status"] = "failed"
        active = {e["user"] for e in sched.values() if e["status"] == "queued"}
        for k in sorted(cands, key=lambda k: -cands[k]["n"]):
            if len(active) >= cfg.slskd_max_users:
                break
            if k not in sched and k not in hold and cands[k]["top"] and cands[k]["top"][0][3] not in active:
                enqueue(cfg, sched, k, 0, cands)
                active.add(sched[k]["user"])
        save(cfg, "sched.json", sched, batch)
        finished = sum(e["status"] in ("done", "failed") for e in sched.values())
        pending = [k for k in cands if cands[k]["top"] and k not in sched and k not in hold]
        core.status(cfg, "soulseek downloads", finished, len(sched) + len(pending), f"{len(active)} peers busy")
        if not pending and all(e["status"] in ("done", "failed") for e in sched.values()):
            break
        time.sleep(poll)
    core.status(cfg, "soulseek downloads", finished=f"soulseek: {sum(e['status'] == 'done' for e in sched.values())} albums downloaded")


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,bits_per_raw_sample,bits_per_sample:"
                        "format=duration,bit_rate", "-of", "json", str(path)], capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


def cliff(path, dur):
    """(drop in dB, frequency) of the sharpest high-frequency cutoff: lossy encoders leave one at 15-19.5 kHz."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(max(0, dur / 2 - 10)), "-t", "20", "-i", str(path),
                        "-ac", "1", "-ar", "44100", "-f", "f32le", "-"], capture_output=True)
    x = np.frombuffer(r.stdout, dtype=np.float32)
    if len(x) < 44100 * 3:
        return None
    n = 4096
    w = np.hanning(n)
    p = 10 * np.log10(np.mean([np.abs(np.fft.rfft(x[i:i + n] * w)) ** 2 for i in range(0, len(x) - n, n)], axis=0) + 1e-20)
    fq = np.fft.rfftfreq(n, 1 / 44100)
    band = lambda a, b: p[(fq >= a) & (fq < b)].mean()
    return max(((band(e - 1000, e - 100) - band(e + 100, e + 1100), e) for e in range(15000, 20500, 250)), default=(0, 0))


def verdict(cfg, lib_path: Path, new: Path, live: bool) -> dict:
    row = {"library_path": core.rel_to(lib_path, cfg.music_dir), "new_path": str(new), "verdict": "missing"}
    if not new.exists() or not lib_path.exists():
        row["note"] = "download missing" if not new.exists() else "library file not found (moved?)"
        return row
    old_t = core.read(lib_path)
    old_len = getattr(getattr(old_t, "info", None), "length", 0)
    row["old_kbps"] = getattr(getattr(old_t, "info", None), "bitrate", 0) // 1000
    pr = probe(new) or {}
    if not pr.get("streams") or "duration" not in pr.get("format", {}):
        return row | {"verdict": "mismatch", "note": "does not decode"}
    claimed, nd = core.counted_length(core.read(new)), core.decode(new)[1]
    if not nd or claimed - nd > 0.5:
        return row | {"verdict": "mismatch", "note": f"cut off or damaged: {nd:.0f} of {claimed:.0f} s decode"}
    dd = abs(nd - old_len)
    s = pr["streams"][0]
    sus, note = False, ""
    if new.suffix.lower() == ".flac":
        row["format"], row["quality"] = "flac", f"{s.get('bits_per_raw_sample') or s.get('bits_per_sample')}bit"
        c = cliff(new, nd)
        sus = bool(c and c[0] >= 35 and c[1] < 19500)
        note = f"cliff {c[0]:.0f} dB at {c[1]} Hz" if c else "spectrum n/a"
    else:
        row["format"], row["quality"] = "mp3", str(int(pr["format"].get("bit_rate", 0)) // 1000)
    v = "ok"
    if dd > (5 if live else 3):
        v = "mismatch"
    elif sus:
        v = "suspect-transcode"
    elif live and dd > 1.5:
        v = "different-source"
    score, why = same_recording(lib_path, new)
    if v == "ok" and why:
        v = "not-proven"
    return row | {"duration_diff": f"{dd:.2f}", "verdict": v, "same_recording": f"no: {why}" if why else f"yes ({score:.3f})",
                  "note": note}


def verify(cfg, batch="") -> None:
    if not cfg.slskd_downloads:
        raise core.TuneupError("set [soulseek] downloads_dir in tuneup.toml")
    cands, sched = load(cfg, "cands.json", {}, batch), load(cfg, "sched.json", {}, batch)
    done = load(cfg, "verified.json", {}, batch)
    mp = core.load_manifest(cfg.work_dir)
    for k, e in sched.items():
        if e["status"] != "done" or k in done and all(r["verdict"] != "missing" for r in done[k]):
            continue
        files = cands[k]["top"][e["idx"]][7]
        rows = []
        for (rel, (fname, _, _)), was in zip(files.items(), done.get(k) or [None] * len(files)):
            if was and was["verdict"] != "missing":
                rows.append(was)  # may be swapped by now
                continue
            local = cfg.slskd_downloads / e["folder"].replace("\\", "/").split("/")[-1] / fname.replace("\\", "/").split("/")[-1]
            rows.append(verdict(cfg, core.resolve(cfg.music_dir / rel, mp), local, cands[k]["live"]))  # paths may have moved
        done[k] = rows
        save(cfg, "verified.json", done, batch)
        print(k, sum(r["verdict"] == "ok" for r in rows), "/", len(rows), "ok", flush=True)
        for r in rows:
            if r.get("same_recording"):
                print("   same recording", r["same_recording"], "-", r["library_path"], flush=True)


def assemble(cfg, batch="") -> Path:
    rank = {"ok": 0, "not-proven": 1, "different-source": 2, "suspect-transcode": 3, "mismatch": 4, "missing": 5}
    best = {}
    for rows in load(cfg, "verified.json", {}, batch).values():
        for r in rows:
            if r["library_path"] not in best or rank[r["verdict"]] < rank[best[r["library_path"]]["verdict"]]:
                best[r["library_path"]] = r
    name = f"soulseek-swap{'-' + batch if batch else ''}.tsv"
    out = core.write_tsv(cfg.work_dir / "proposals" / name, sorted(best.values(), key=lambda r: r["library_path"]),
                         SWAP_FIELDS)
    counts = defaultdict(int)
    for r in best.values():
        counts[r["verdict"]] += 1
    print(f"{dict(counts)} -> {out}\nApprove the `ok` rows you want (playbooks/soulseek.md), then: tuneup soulseek swap {out}")
    return out


def batches(cfg) -> list[str]:
    root = cfg.work_dir / "soulseek"
    return [""] + sorted(d.name for d in root.iterdir() if d.is_dir()) if root.is_dir() else [""]


def retry(cfg) -> str:
    """New batch over everything still below the floor (incl. albums that failed or found nothing), holding back
    albums where an earlier batch only found other tapings or fake FLACs. Earlier batches stay as they are."""
    hold = set()
    for b in batches(cfg):
        for k, rows in load(cfg, "verified.json", {}, b).items():
            if any(r["verdict"] in ("different-source", "suspect-transcode") for r in rows):
                hold.add(k)
    n = 1
    while sdir(cfg, f"retry-{n}").joinpath("cands.json").exists() or sdir(cfg, f"retry-{n}").joinpath("hold.json").exists():
        n += 1
    batch = f"retry-{n}"
    save(cfg, "hold.json", sorted(hold), batch)
    print(f"batch {batch}: holding {len(hold)} albums with earlier different-source / suspect-transcode verdicts")
    find(cfg, batch)
    print(f"next: tuneup soulseek run --batch {batch}, then verify and assemble with --batch {batch}, "
          f"then swap the approved rows of proposals/soulseek-swap-{batch}.tsv")
    return batch


def keep_notes(old: Path, new: Path) -> None:
    """Give the new file the library file's comments and embedded lyrics, which easy tags do not show in MP3, and
    remove the peer's comments and ReplayGain."""
    try:
        frames = [f for f in ID3(old).values() if f.FrameID in ("COMM", "USLT", "SYLT")
                  and f.desc not in ("iTunNORM", "iTunSMPB")]  # iTunes loudness and gapless data of the old audio
    except ID3NoHeaderError:
        frames = []
    if new.suffix.lower() == ".flac":
        f = FLAC(new)
        for key, kind in (("comment", "COMM"), ("lyrics", "USLT")):
            texts = [x for fr in frames if fr.FrameID == kind for x in ([fr.text] if isinstance(fr.text, str) else fr.text)]
            if texts:
                f[key] = texts
        f.save()
        return
    apev2.delete(new)  # mp3gain keeps its values there
    tags, gain = gain_tags(new)
    for k in gain:
        del tags[k]
    for kind in ("COMM", "USLT", "SYLT") if any(f.FrameID != "COMM" for f in frames) else ("COMM",):
        tags.delall(kind)
    for f in frames:
        tags.add(f)
    tags.save(new)


def swap(cfg, tsv, dry_run=False) -> None:
    from .embed import pictures, set_pictures
    rows = [r for r in core.read_tsv(tsv) if r.get("approve", "").strip().lower() in APPROVED]
    refused = [r for r in rows if r["verdict"] != "ok"]
    if refused:
        raise core.TuneupError(f"{len(refused)} approved rows are not verdict 'ok' (e.g. {refused[0]['library_path']}): "
                               "only verified upgrades are swapped")
    outside = [r for r in rows if not core.inside(cfg.music_dir / r["library_path"], cfg.music_dir)]
    if outside:
        raise core.TuneupError(f"{outside[0]['library_path']} is outside music_dir; nothing was swapped")
    mp = core.load_manifest(cfg.work_dir)
    n = 0
    with core.writer(cfg, "soulseek-swap", f"soulseek swap {tsv}") as run:
        for r in rows:
            old, src = core.resolve(cfg.music_dir / r["library_path"], mp), Path(r["new_path"])
            new = old.with_suffix(src.suffix.lower())
            if not (old.exists() and src.exists() and run.in_library(old)) or (new != old and new.exists()):
                print("skip", r["library_path"])
                continue
            _, why = same_recording(old, src)  # again, because either file may have changed since verify
            if why:
                print(f"skip {r['library_path']}: {why}")
                continue
            print(("would swap " if dry_run else "swap ") + core.rel_to(old, cfg.music_dir))
            if dry_run:
                continue
            incoming = core.free_name(cfg.staging_dir / "incoming" / core.rel_to(new, cfg.music_dir))
            incoming.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, incoming)  # the download itself stays where slskd put it
            nt = core.read(incoming)
            if nt.tags is None:
                nt.add_tags()
            nt.tags.clear()
            for k, v in core.snapshot(core.read(old)).items():
                if k not in NO_COPY and core.can_write(nt, k):
                    nt.tags[k] = v
            nt.save()
            if old.suffix.lower() == ".mp3" and new.suffix.lower() in (".mp3", ".flac"):
                keep_notes(old, incoming)
            if old.suffix.lower() in (".mp3", ".flac") and new.suffix.lower() in (".mp3", ".flac"):
                set_pictures(incoming, pictures(old))
            staged = run.stage(old, "replaced")
            run.move(incoming, new)
            for ext in core.SIDECARS:
                if staged.with_suffix(ext).exists():
                    run.move(staged.with_suffix(ext), new.with_suffix(ext))
            n += 1
    core.status(cfg, "soulseek swap", finished=f"soulseek swap: {n} tracks upgraded")
    print(f"swapped {n}. Old files are in {cfg.staging_dir / 'replaced'}. Then: tuneup replaygain, tuneup rescan")
