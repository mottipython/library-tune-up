"""Fix albums whose tracks share a disc/track number.

1. Files with MusicBrainz recording + release IDs get their position from that release.
2. Proven copies (identical decoded audio, or same fingerprint and duration) go to a last disc "Second copies".
   Similar names prove nothing: those files are only renumbered, never treated as copies.
3. Remaining collisions are renumbered after the last track of their disc; files renamed (D-)NN - Title.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from . import core

_releases: dict = {}


def release_positions(cfg, rid: str) -> dict:
    if rid not in _releases:
        rel = core.http(cfg, f"https://musicbrainz.org/ws/2/release/{rid}?inc=recordings&fmt=json") or {}
        _releases[rid] = {t["recording"]["id"]: (m["position"], t["position"], len(rel["media"]))
                          for m in rel.get("media", []) for t in m.get("tracks", [])}
    return _releases[rid]


def same_audio(a: dict, b: dict) -> bool:
    if not (a["md5"] and b["md5"]):
        return False  # damaged files prove nothing, not even with equal fingerprints
    if a["md5"] == b["md5"]:
        return True
    return bool(a["fp"] and b["fp"] and a["fp"][1] == b["fp"][1] and abs(a["fp"][0] - b["fp"][0]) <= 1)


def plan_folder(cfg, folder: Path, use_mb=True) -> list[dict]:
    info = []
    for f in sorted(p for p in folder.iterdir() if core.is_audio(p)):
        t = core.read(f)
        if t is None:
            continue
        g = lambda k: core.text(t, k).split("; ")[0]
        info.append({"f": f, "title": g("title") or f.stem, "len": getattr(t.info, "length", 0),
                     "d": core.num(g("discnumber")), "n": core.num(g("tracknumber")),
                     "rec": g("musicbrainz_trackid"), "rel": g("musicbrainz_albumid"), "sub": g("discsubtitle")})
    discs = 1
    if use_mb and cfg.musicbrainz_contact:
        for i in info:
            if i["rec"] and i["rel"] and (pos := release_positions(cfg, i["rel"]).get(i["rec"])):
                i["d"], i["n"], discs = pos[0], pos[1], max(discs, pos[2])
    for i in info:
        i["d"] = i["d"] or 1
    clash = Counter((i["d"], i["n"]) for i in info)
    suspects = [i for i in info if clash[(i["d"], i["n"])] > 1]
    by_len = sorted(suspects, key=lambda i: i["len"])
    for i in suspects:  # only files with a near-equal duration partner get the expensive checks
        if any(j is not i and abs(j["len"] - i["len"]) <= 1 for j in by_len):
            i["md5"], i["fp"] = core.audio_md5(i["f"]), core.fingerprint(i["f"])
        else:
            i["md5"], i["fp"] = "", None
    second, kept = [], []
    for i in sorted(suspects, key=lambda i: (" (" in i["f"].stem, i["f"].name)):  # "x (2).mp3" is the copy
        (second if any(same_audio(i, k) for k in kept) else kept).append(i)
    discs = max([discs] + [i["d"] for i in info if i not in second])
    for k, i in enumerate(sorted(second, key=lambda i: (i["d"], i["n"], i["f"].name)), 1):
        i["d"], i["n"], i["sub"] = discs + 1, k, "Second copies"
    total = discs + (1 if second else 0)
    seen, last = Counter(), defaultdict(int)
    for i in info:
        last[i["d"]] = max(last[i["d"]], i["n"])
    for i in sorted(info, key=lambda i: (i["d"], i["n"], i["f"].name)):
        if seen[(i["d"], i["n"])] or not i["n"]:
            last[i["d"]] += 1
            i["n"] = last[i["d"]]
        seen[(i["d"], i["n"])] += 1
    for i in info:
        i["total"] = total
    return info


def needs_fix(folder: Path) -> bool:
    nums = Counter()
    for f in folder.iterdir():
        if core.is_audio(f) and (t := core.read(f)) is not None:
            nums[(core.num(core.text(t, "discnumber")) or 1, core.num(core.text(t, "tracknumber")))] += 1
    return any(c > 1 for c in nums.values())


def run(cfg, folders=None, dry_run=False) -> None:
    dirs = [Path(x) for x in folders] if folders else [d for d in core.album_dirs(cfg) if needs_fix(d)]
    if not dirs:
        print("no album has duplicate track numbers")
        return
    plans = {d: plan_folder(cfg, d) for d in dirs}
    for d, info in plans.items():
        print("##", core.rel_to(d, cfg.music_dir))
        for i in sorted(info, key=lambda i: (i["d"], i["n"])):
            print(f"  {i['d']}-{i['n']:02d} {'[second copy] ' if i['sub'] == 'Second copies' else ''}{i['title']}")
    if dry_run:
        return
    with core.writer(cfg, "dupnums", "dupnums") as w:
        for d, info in plans.items():
            renames = []
            for i in info:
                ch = {"discnumber": f"{i['d']}/{i['total']}", "tracknumber": str(i["n"])}
                if i["sub"] == "Second copies":
                    ch["discsubtitle"] = i["sub"]
                w.write_tags(i["f"], ch)
                renames.append((i["f"], i["f"].with_name(core.track_name(core.read(i["f"]), i["f"]))))
            core.rename_many(w, renames)
    core.status(cfg, "dupnums", finished=f"dupnums: {len(plans)} albums renumbered")
    print(f"{len(plans)} albums fixed. Undo: tuneup undo {w.id}")
