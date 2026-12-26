# Library tune-up

Turn a messy music folder into a tidy one without ever losing a file. `tuneup` finds what is wrong
(junk titles, missing years, live tapes named `gd77-05-08d1t03`, albums split over folders, missing
covers, low-bitrate MP3s) and writes proposals. Your LLM coding agent (Claude Code, Codex, Gemini
CLI, Cursor, Copilot) does the research and fills in the answers with sources. You approve. `tuneup`
applies the approved changes with a backup of every tag and a journal of every move, so any step can
be undone. It was built for a ~5,600-track library of studio albums and live tapes served by
Navidrome, and works with any folder of MP3/FLAC/M4A/OGG files.

![The status page](docs/status-demo.png)

The status page ([live demo](https://mottipython.github.io/library-tune-up/)) shows what the kit or
your agent is doing right now.

## Before and after (a made-up example)

```
Before                                        After
the band/misc/track_01.mp3                    The Band/Greatest Hits/01 - Opening Song.mp3
the band/misc/02 song two.mp3                 The Band/Greatest Hits/02 - Song Two.mp3
Jam Band/jb1997-11-22.sbd/d1t01.mp3           Jam Band/1997-11-22 · Hampton Coliseum, Hampton, VA/1-01 - Intro.mp3
Jam Band/jb1997-11-22.sbd/d2t01.mp3           Jam Band/1997-11-22 · Hampton Coliseum, Hampton, VA/2-01 - Jam.mp3
Jam Band/jb1997-11-22.sbd/d2t01 (2).mp3       Jam Band/1997-11-22 · Hampton Coliseum, Hampton, VA/3-01 - Jam.mp3   (disc "Second copies")
```

Album tags become `Jam Band · 1997-11-22 · Hampton Coliseum, Hampton, VA` with discs "Set I",
"Set II"; every album gets a `cover.jpg`; years, genres, MusicBrainz IDs, ReplayGain and synced
lyrics are filled in where the evidence is good.

## Requirements

| What | Required? | What it unlocks |
|---|---|---|
| Linux, macOS or Windows | yes | developed and tested on Linux; macOS and Windows should work but are untested |
| Python 3.11+ | yes | the `tuneup` command |
| Free disk space | yes | staging holds anything taken out of the library (replaced files): plan for ~10% of the library on the same disk; the work folder is small |
| ffmpeg + ffprobe | yes | duplicate checks (decoded-audio hash), verifying downloads, tests |
| fpcalc (Chromaprint) | optional | acoustic fingerprints: identify mystery tracks, prove duplicates, merge shows held twice, swap in Soulseek upgrades |
| AcoustID API key (free) | optional | look fingerprints up ([get one](https://acoustid.org/new-application)) |
| rsgain | optional | ReplayGain loudness tags |
| rclone | optional | offsite backups (any cloud rclone supports) |
| Docker | optional | `tuneup rescan` for Navidrome; running Navidrome/slskd from `deploy/` |
| Navidrome | optional | the music server this was built for; any server that reads tags works |
| slskd + your own Soulseek account | optional | upgrading low-bitrate tracks |
| An LLM coding agent, or a chat LLM | recommended | the judgment: research, evidence, proposals. Without one you fill the proposal files yourself |

`tuneup doctor` checks all of this and prints the install command for your system.

## Install

```sh
git clone https://github.com/mottipython/library-tune-up
cd library-tune-up
pipx install -e .          # or: python3 -m venv .venv && .venv/bin/pip install -e .
tuneup setup               # asks a few questions, writes tuneup.toml, runs tuneup doctor
```

`tuneup setup` walks you through the music folder, staging folder, MusicBrainz contact, AcoustID,
Navidrome, Soulseek and backups. It asks before installing anything and never runs `sudo` silently.
Run it again any time to change answers. Or copy `tuneup.example.toml` to `tuneup.toml` and edit it.

## Quickstart

### With a coding agent

Open your agent in the `library-tune-up` folder and type:

> Read AGENTS.md and tune up my music library.

The agent runs `tuneup doctor`, audits the library, and works through one kind of fix at a time,
showing you each proposal file with its sources before anything is written. `AGENTS.md` is the
instruction file every supported agent reads (via `CLAUDE.md`, `GEMINI.md`,
`.github/copilot-instructions.md`, `.cursor/rules/` or the Claude Code skill in `.claude/skills/`).

### By hand

```sh
tuneup init                         # work folder + HANDOFF.md
tuneup audit                        # what is wrong, biggest first
tuneup propose titles               # writes tuneup-work/proposals/titles.tsv
# fill the `new`, `confidence`, `evidence` columns (or paste chunks into a chat LLM, see prompts/)
# put y in the `approve` column of rows you accept
tuneup apply tuneup-work/proposals/titles.tsv --dry-run
tuneup apply tuneup-work/proposals/titles.tsv
tuneup audit                        # check the result
tuneup undo --last                  # changed your mind? dry run first, then --yes
```

## What a run looks like

1. **Audit**: `tuneup audit` reads every tag (read-only) and lists the problems.
2. **Proposals**: `tuneup propose <kind>` writes a TSV with one row per tag change: `path`, `field`,
   `old` (the current value), and empty `new`, `confidence`, `evidence`, `note`, `approve` columns,
   plus whatever evidence the tool can see itself (duration, file name, fingerprint match).
3. **Judgment**: your agent fills `new` with a cited source and a confidence, following the
   matching playbook in `playbooks/`.
4. **You approve**: mark `y` in `approve`, or tell your agent which rows (e.g. "all HIGH rows").
5. **Apply**: `tuneup apply FILE` checks each row's `old` still matches the file (if anything
   changed since, it refuses the whole file), backs up the tags, writes, renames files to
   `NN - Title.ext` where titles or numbers changed, and journals everything.
6. **Undo** any run later with `tuneup undo`.

See [CHANGELOG.md](CHANGELOG.md) for what changed in each release.

## Safety model

- **Never deletes audio.** Files leave the library only by a logged move into `staging_dir`.
  The code has no delete path for audio (a test checks this).
- **Never dedupes by name.** Copies must have identical decoded audio or matching fingerprints, and
  even then they go to a "Second copies" disc, not the bin.
- **Everything is journaled**: each write session gets `tuneup-work/journal/<run id>/` with a backup
  of every file's tags before the change, every move, every created file, and replaced cover art.
- **Undo** reverses any run, or all of them (below).
- **One writer at a time**: a lock file (`tuneup-work/.writer.lock`). Other scripts can share it:
  `flock tuneup-work/.writer.lock <command>`.
- **File count check**: the number of audio files in the library is counted before and after each
  write session. It may change only by the files that session itself moved to or from staging
  (e.g. a merged show's second copy); anything else stops `tuneup` with the command to undo.
- **Approval**: nothing from a proposal is applied unless its row is approved.
- **Privacy**: lookups send only what they need (artist, album, a date, a fingerprint). Proposal
  files use paths relative to your music folder. API keys live in environment variables.

## Features and commands

| Command | What it does |
|---|---|
| `tuneup setup` / `tuneup doctor` | guided setup; check tools, config and services, with the fix for each gap |
| `tuneup audit` | health report: split albums, artist spellings, junk titles, missing numbers/years, duplicate numbers, low bitrate, missing covers |
| `tuneup audit --accept` / `--check` | take today's state as normal; later checks fail when any problem count grows or audio files disappear |
| `tuneup propose KIND` | proposal TSV for `titles`, `numbers-years`, `casing`, `genres` (prefilled from the album's, else the artist's, most common genre), `mb-ids`, `live-names`, `sets`, `mystery-tracks`, `duplicates` |
| `tuneup approve FILE --confidence HIGH` | mark rows approved by filter (only the filter you chose) |
| `tuneup apply FILE` | apply approved rows (`--dry-run`, `--min-confidence`) |
| `tuneup reorg plan` / `apply PLAN` | folder layout `Artist/Album/NN - Title.ext`, compilations under `Various Artists/` |
| `tuneup live plan` / `apply FILE` | live tapes to one album per show, `Band · YYYY-MM-DD · Venue, City`, sets as discs (venues and Phish setlists from phish.in and relisten) |
| `tuneup covers` | `cover.jpg` for every album: Cover Art Archive, phish.in, then a generated poster (`--no-generate` to skip) |
| `tuneup covers prompts` / `place` | painted covers for live shows, see below |
| `tuneup embed-covers` | embed `cover.jpg` into MP3/FLAC files (old pictures saved for undo) |
| `tuneup replaygain` | ReplayGain tags with rsgain |
| `tuneup lyrics` | lyrics from LRCLIB: synced `.lrc` when the length matches, else plain `.txt`; live shows get plain lyrics only; jams, tuning and listed artists are skipped |
| `tuneup artist-photos` | `artist.jpg` per artist folder from Deezer (exact name match) or Wikimedia Commons (via the MusicBrainz ID); never replaces an existing one |
| `tuneup merge-shows plan` / `apply FILE` | one album per show when a show is held twice (two sources, or MP3 + FLAC), proven same audio only, see below |
| `tuneup mb lookup` / `apply FILE` | MusicBrainz IDs and genres; applies HIGH-confidence rows only |
| `tuneup dupnums [FOLDER...]` | fix clashing track numbers; proven copies to a "Second copies" disc |
| `tuneup soulseek find/run/verify/assemble/swap/retry` | upgrade low-bitrate tracks, see below |
| `tuneup backup` / `backup --check` | offsite backup with rclone; watchdog that fails when no clean backup finished in 36 hours |
| `tuneup schedule install/remove/status` | nightly backup, daily backup watchdog, weekly audit check, phone alert when any of them fails |
| `tuneup status` / `tuneup note` | the status page on 127.0.0.1; add a line to its to-do list |
| `tuneup history` / `tuneup undo` | list runs; reverse them |
| `tuneup rescan` | ask Navidrome (in Docker) to rescan |

## Cover art for live shows

Official releases get their real cover. Live tapes usually have none, so the kit helps you have
one painted per show:

1. `tuneup covers prompts` writes `tuneup-work/cover_prompts.md`: one entry per show without real
   art, with the band, date, venue, city, season and the show's longest jams.
2. Your agent rewrites each entry's scene following `playbooks/covers.md`: the venue as it looked
   that year, the season's light and weather, the era's crowd, a nod to a song, the band's visual
   world described in words.
3. Paste `prompts/cover-art.md` and the entries into any image model (Gemini, ChatGPT, ...), save
   each image under the file name it gives.
4. `tuneup covers place tuneup-work/cover_prompts.slugs.tsv <image folder>` crops each to a square,
   adds a band of text (band, date, venue) and saves `cover.jpg`. Undo puts the old covers back.

Band logos and iconography may be trademarks: fine to evoke in a personal library, but the kit only
describes motifs in words and ships no band artwork.

## Soulseek upgrades (optional)

For MP3s below your quality floor (default 256 kbps), `tuneup` can look for better copies through
[slskd](https://github.com/slskd/slskd), a Soulseek client with an API.

- You need your own Soulseek account. `deploy/slskd/` has a compose file (web/API on 127.0.0.1
  only) and a tuned `slskd.yml`. Forward the listen port, share something back, keep upload slots open.
- `find` searches per album, `run` downloads from at most `max_users` peers at once and retries
  another peer when one stalls, `verify` checks every file (decodes, duration matches, and FLACs
  are checked for the high-frequency "cliff" that gives away an MP3 dressed up as FLAC) and compares
  the audio with your file, `assemble` writes `proposals/soulseek-swap.tsv` with a verdict per track.
  You approve `ok` rows, then `swap` puts the new file in place with the old file's tags and moves the
  old file to staging.
- A download only replaces your file when the audio proves that it is the same recording. The whole
  track is fingerprinted, and the 10 seconds that match worst decide, so a matching start or a good
  average is not enough. `verify` prints the result and `assemble` writes it to the `same_recording`
  column. `swap` compares again just before it copies, and skips the track with a reason if there is
  any doubt, also when `fpcalc` is missing or a track is under 20 seconds. Nothing overrides this. It
  is strict on purpose: most other mixes and copies that run at a slightly different speed are refused too.
- A live track whose length differs by a second or more is usually another taping, not an upgrade:
  it gets the verdict `different-source` and is not swapped.
- `retry` starts a new batch (in its own folder, earlier batches stay as they were) over everything
  still below the floor, including albums that failed or found nothing before. Albums where an
  earlier batch only found other tapings or fake FLACs are held back. Then `run`, `verify` and
  `assemble` with `--batch retry-1`, and `swap` the approved rows of `proposals/soulseek-swap-retry-1.tsv`.
- What you download is your legal responsibility.

## Shows held twice

Tape collections often hold the same show twice: a "(2nd source)" folder, or MP3 and FLAC of the
same tracks side by side. `tuneup merge-shows plan` finds them (same band and date) and pairs
tracks only when the durations agree within 1.5 s **and** the audio is proven the same (identical
decoded audio, or Chromaprint similarity above 0.85; needs fpcalc). Pairs whose titles differ are
flagged for you. A real second taping never pairs: its audio differs. You approve rows, then
`tuneup merge-shows apply FILE` keeps the better copy of each track (FLAC over lossy, then bitrate)
under the main copy's tags and file name (keeping its own ReplayGain), moves the other copy to
staging, and removes the second folder once nothing is left in it. ReplayGain is redone for the
merged albums. `tuneup undo` puts everything back. After merging, run `tuneup audit --accept` so the
weekly check does not alarm about the smaller file count.

## Scheduled jobs and alerts

`tuneup schedule install` shows the systemd user units it would add and installs them after you say
yes (`--dry-run` only prints them):

- nightly `tuneup backup` (only if a backup remote is set), 04:30;
- daily `tuneup backup --check`, 09:00: fails when no clean backup finished in 36 hours;
- weekly `tuneup audit --check`, Sunday 10:00: fails when any problem count grows past the baseline
  you accepted with `tuneup audit --accept`, or audio files disappear;
- `tuneup-notify-failure@`: when any of them fails, an ntfy alert with the last log lines
  (nothing is sent if `ntfy_url` is unset).

Timers run only while you are logged in unless lingering is on; `tuneup schedule install` offers
`sudo loginctl enable-linger $USER` and asks first. `tuneup schedule remove` takes them all out.
On macOS and Windows it prints the equivalent launchd / Task Scheduler setup instead.

## Backups

`tuneup backup` mirrors your music folder and the work folder with rclone. Files that change or
disappear locally are kept on the remote under `<name>-old/<date>/`, so a mistake does not wipe your
backup. Files listed under `[backup] secrets` go only to an encrypted rclone crypt remote. Set it up
with `rclone config` (for Google Drive, make your own OAuth client ID: the shared one is slow), and
save the crypt passwords in your password manager. `tuneup backup --dry-run` shows what would happen.
Failures can ping your phone via ntfy (`ntfy_url`).

## Undo everything

Every write session is a run in `tuneup-work/journal/`.

```sh
tuneup history              # list runs, newest last
tuneup undo RUN_ID          # what undoing that run would do (dry run)
tuneup undo RUN_ID --yes    # do it
tuneup undo --last --yes    # the newest run
tuneup undo --all           # back to before the first run, newest run first (dry run)
tuneup undo --all --yes
```

Undo restores tags, moves files back in reverse order, brings staged originals back, puts back
embedded pictures, and removes only files the run itself created (a `.lrc` or `cover.jpg`; a copy is
kept in the undo's journal). If a file changed after the run, undo refuses unless you add `--force`;
undo later runs first. Undo never deletes audio either: anything in the way goes to staging.

To remove the kit completely: `tuneup undo --all --yes` if you want your library back as it was,
then `pipx uninstall library-tune-up`, and delete the work and staging folders once you are sure.

## Navidrome notes

- Navidrome reads tags; after changes run `tuneup rescan` (or "Rescan" in its web UI).
- Live shows render best with the companion plugin
  [navidrome-live-covers](https://github.com/mottipython/navidrome-live-covers).
- Files moved by `reorg` show as "missing" in Navidrome until a full scan; then remove them under
  Settings > Missing Files (that only cleans Navidrome's database, not your disk).
- `deploy/navidrome/compose.yml` runs Navidrome with the music mounted read-only.

## Troubleshooting / FAQ

- **"MusicBrainz needs a contact"**: set `musicbrainz_contact` in `tuneup.toml`. MusicBrainz allows
  1 request per second; `tuneup` waits accordingly, so big lookups take a while (and are cached).
- **HTTP 429 / 503**: a service is rate-limiting; `tuneup` backs off and retries. Just let it run.
- **Navidrome does not show the changes**: `tuneup rescan --full`.
- **"refusing to apply"**: a file changed since the proposal was written. Re-run `tuneup propose`
  for that kind; your agent can carry its answers over by path.
- **"audio file count changed"**: something added or removed audio during a run (maybe another
  program). Nothing more is done; check, then `tuneup undo <run> --yes` if needed.
- **Interrupted run** (power cut, Ctrl+C): `tuneup history` shows it as INTERRUPTED. Re-run the same
  command (apply skips rows already done) or undo it. Lyrics, MusicBrainz and Soulseek jobs resume.
- **Fake FLACs**: `soulseek verify` flags them as `suspect-transcode`; they are never swapped.
- **"staging_dir must be on the same filesystem"**: moves must be renames; put staging on the music disk.

## Contributing

Issues and pull requests are welcome. Keep code small and readable; all writes go through
`tuneup/core.py` (lock, journal, backup, logged moves, count check). Run `ruff check .` and `pytest`
(the tests build a tiny synthetic library with ffmpeg). New judgment kinds need a playbook.

## Security

See [SECURITY.md](SECURITY.md). Report vulnerabilities privately via GitHub's "Report a vulnerability".

## License

MIT, see [LICENSE](LICENSE).

## Credits

Data and tools this kit relies on: [MusicBrainz](https://musicbrainz.org) and the
[Cover Art Archive](https://coverartarchive.org), [AcoustID / Chromaprint](https://acoustid.org),
[LRCLIB](https://lrclib.net), [phish.in](https://phish.in), [Relisten](https://relisten.net),
the [Internet Archive Live Music Archive](https://archive.org/details/etree),
[setlist.fm](https://www.setlist.fm), [Navidrome](https://www.navidrome.org),
[slskd](https://github.com/slskd/slskd), [rsgain](https://github.com/complexlogic/rsgain),
[rclone](https://rclone.org), [FFmpeg](https://ffmpeg.org), [mutagen](https://github.com/quodlibet/mutagen),
[Pillow](https://python-pillow.org), [NumPy](https://numpy.org). The status page tips its hat to
Terry Gilliam's cut-out animation. Please support the free databases you use: contribute edits
back to MusicBrainz, setlist.fm and the Live Music Archive.
