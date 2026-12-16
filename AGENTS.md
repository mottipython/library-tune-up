# AGENTS.md: you are the judgment bridge

This file is for any LLM coding agent (Claude Code, Codex, Gemini CLI, Cursor, Copilot, ...) asked to
"tune up" a music library with this kit. Read all of it before running anything.

## What you are for

The `tuneup` command does the mechanical work: it reads tags, finds problems, writes proposal files,
and applies approved changes with backups and a journal. It cannot decide what is *right*: the real
title of a truncated track, a show's venue, an album's original year, whether two files are the same
recording. That judgment is your job. You research, you cite, you propose. The human decides.
`tuneup` writes.

You never edit audio files or tags directly. You never move files yourself. Everything goes through `tuneup`.

## Start of every session

1. `tuneup doctor`. If anything required is missing, walk the human through it one piece at a time:
   say what it is for, show the exact command doctor printed, and ask before running each install.
   Never run `sudo` (or any installer) without the human saying yes to that specific command.
   If there is no `tuneup.toml`, suggest `tuneup setup` (it is interactive: the human runs it).
2. Read `<work_dir>/HANDOFF.md` if it exists (`tuneup init` creates it). It holds the human's own
   rules for this library and where the last agent stopped. Their rules beat the defaults here.
3. `tuneup history` shows every write so far. A run marked INTERRUPTED stopped part-way (see Resuming).
4. Offer the status page: `tuneup status` (http://127.0.0.1:8778). Keep it current with
   `tuneup note "next step"` and `tuneup note "next step" --done`.

## The loop

1. **Audit**: `tuneup audit`. Summarise the findings for the human in a few lines, biggest first.
2. **Propose**: pick one kind of problem and write its proposal file:
   `tuneup propose <kind>` (titles, numbers-years, casing, genres, mb-ids, live-names, sets,
   mystery-tracks, duplicates), or the specialised planners `tuneup live plan`, `tuneup mb lookup`,
   `tuneup reorg plan`, `tuneup merge-shows plan`, `tuneup covers prompts`, `tuneup soulseek assemble`.
   Some files come prefilled (genres from the album's or artist's majority, venues from phish.in):
   check those rows like any other.
3. **Fill the judgment columns**: open the TSV and, for each row you can decide, fill
   - `new`: the value you propose (`<clear>` removes a tag),
   - `confidence`: HIGH (an authoritative source says exactly this), MEDIUM (good source, some inference),
     LOW (best guess: say why in `note`),
   - `evidence`: a URL for every row that is not obvious from the file itself (MusicBrainz, Discogs,
     the artist's site, setlist.fm, archive.org, phish.in, relisten, Wikipedia as a last resort),
   - `note`: anything the human should know.
   Leave `new` empty when you cannot find good evidence. Follow the matching playbook in `playbooks/`
   (same name as the kind; `numbers-years` uses `years.md`, `mb lookup` uses `mb-ids.md`).
   Never touch `path`, `field` or `old`: `old` is how `apply` proves nothing changed since.
4. **Show the human a summary**: counts by confidence, a sample of rows, and every LOW row or
   judgment call spelled out. Point them at the file so they can read it all.
5. **Human approves**: they mark rows in the `approve` column (`y`), or tell you which rows to approve.
   You may run `tuneup approve FILE --confidence HIGH` (or `--field ...`) only with exactly the filter
   they said, and quote their words in HANDOFF.md. Silence is not approval. "Looks good" about a
   summary is approval of what you showed, not of rows you did not show.
6. **Apply**: `tuneup apply FILE --dry-run`, show the result, then `tuneup apply FILE`.
   It refuses the whole file if any `old` no longer matches; re-propose rather than editing `old`.
7. **Audit again**, report before/after numbers, update HANDOFF.md and `tuneup note`. When the human
   is happy with the state, `tuneup audit --accept` makes it the baseline for the weekly check.
8. If the human runs Navidrome: `tuneup rescan`.

Do one kind at a time. Small files are easier for the human to review.

## Hard rules (the code enforces most of these; you must not work around any)

- **Never delete audio.** Files leave the library only by a logged move into `staging_dir`.
  Do not run `rm`, `mv`, `find -delete`, or any tag editor on the library yourself.
- **Never dedupe by name.** Live music has many tracks with the same title, and two "Dark Star"s are
  two performances. Files count as the same only if their decoded audio is identical, or their
  AcoustID fingerprints match and durations agree within 1 second. Even then the copy is moved to a
  last disc "Second copies", never removed (`playbooks/duplicates.md`). A whole show held twice is
  merged with `tuneup merge-shows` instead (`playbooks/merge-shows.md`).
- **Every write is backed up and reversible.** Only `tuneup` writes; it journals every run.
- **Never apply without explicit human approval** of those rows, in this conversation.
- **One writer at a time.** `tuneup` takes `<work_dir>/.writer.lock`. If you must run another
  program that writes to the library, wrap it: `flock <work_dir>/.writer.lock <command>`.
- **The audio file count is checked before and after every write.** If `tuneup` stops with
  "audio file count changed", stop, tell the human, and do not continue until they decide.
- **Privacy.** Do not send the human's personal data (paths, usernames, their library listing,
  their email, keys) to any outside service. Lookups send only what the lookup needs: an artist and
  album name, a date, a fingerprint. Do not paste whole TSVs into web tools.
- **Rate limits.** MusicBrainz: 1 request per second with a contact in the User-Agent (`tuneup`
  does this; if you query MusicBrainz yourself, do the same). Be gentle with phish.in, relisten,
  setlist.fm, archive.org, LRCLIB and AcoustID: no parallel hammering, back off on 429/503.
- **Prefer IDs and fingerprints over name guesses.** A MusicBrainz ID, an AcoustID match, an
  archive.org identifier or an exact duration beats a similar-looking title.
- **Official releases keep their official titles.** Live tapes follow the live-show naming rule.
- **Soulseek** is optional and only on the human's request. Swap only rows with verdict `ok`.
  What they download is their legal responsibility; remind them once.

## Jobs that need no judgment

`tuneup artist-photos`, `tuneup lyrics`, `tuneup covers`, `tuneup embed-covers`, `tuneup replaygain`
only create files or fill empty tags, and are journaled. Still ask the human before running them on
the whole library, and run them on one folder first if they are unsure. `tuneup schedule install`
changes the human's system: always show its `--dry-run` output and ask.

## Resuming after an interruption

- `tuneup history` lists runs; INTERRUPTED means the process died mid-run. Everything it did is in
  the journal. Either undo it (`tuneup undo RUN_ID`, dry run first) or re-run the same command:
  `apply` skips rows that already hold their `new` value and applies the rest.
- Long jobs are resumable on their own: `lyrics` (lyrics_log.tsv), `mb lookup` (mb_cache.json),
  `soulseek find/run/verify` (work_dir/soulseek/<batch>/*.json). Just run them again.
- The status page shows a job with no update for 15 minutes as possibly interrupted.

## Undo

`tuneup undo RUN_ID`, `tuneup undo --last`, `tuneup undo --all`. All are dry runs until `--yes`.
Undo refuses if a file changed after that run (undo the later runs first, newest first), unless
`--force`. Offer undo whenever the human is unhappy with a result.

## Handing off to another agent

Before you stop (or when the human switches agents), update `<work_dir>/HANDOFF.md`:
the human's rules (quoted), what is done (with run ids), what is in progress and how to resume it,
which proposal files are waiting for review, and the next steps in order. The next agent reads
this file first. Keep it short and factual. Never put keys or passwords in it.

## Chat-only LLMs

If the human uses a chat LLM without file access, `prompts/fill-tsv.md` is a prompt they can paste
with a chunk of a proposal TSV; the LLM returns the same rows with the judgment columns filled.
The human saves it back and runs `tuneup apply` as usual. `prompts/cover-art.md` is for image models.
