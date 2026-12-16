# Changelog

## 0.2.0 (2026-12-16)

- `tuneup artist-photos`: `artist.jpg` per artist folder, from Deezer (exact name match, the
  best-known act of that name) or the MusicBrainz ID in the tags, Wikidata and Wikimedia Commons.
  Skip list and aliases in `[artist_photos]`. Never replaces an existing image; undo removes them.
- `tuneup lyrics`: synced `.lrc` only when the LRCLIB length is within 3 s, else plain `.txt`.
  Live shows get plain lyrics only, on an exact artist and title match. Jams, tuning, banter and the
  like are skipped, as are artists in `[lyrics] skip_artists`. `.txt` lyrics move with their track.
  `--plain` is gone (plain is now the default fallback); `--synced-only` turns it off.
- `tuneup merge-shows plan|apply`: merges a show held twice (a second source, or MP3 and FLAC side
  by side) on proven same audio, keeps the better copy, stages the other.
- `tuneup propose genres` prefills empty genres from the album's, else the artist's, most common genre.
- `tuneup schedule install|remove|status`: nightly backup, daily backup watchdog
  (`tuneup backup --check`), weekly `tuneup audit --check` against a baseline set with
  `tuneup audit --accept`, and an ntfy alert when any of them fails. systemd user units on Linux;
  printed launchd / Task Scheduler setup on macOS and Windows.
- `tuneup soulseek retry`: a new batch over what is still below the floor, holding back albums where
  an earlier batch found only other tapings or fake FLACs. `--batch` on find/run/verify/assemble.
- The audio count check allows exactly the files a run itself moved to or from staging.
- `tuneup doctor` reports whether the schedule is installed; `tuneup setup` offers to install it.

## 0.1.0 (2026-12-16)

First public release: setup and doctor, audit, proposals with evidence and approval, apply with
journal and undo, folder reorganisation, live show naming, covers (fetched, generated and painted),
embedded art, ReplayGain, lyrics, MusicBrainz IDs, duplicate track numbers, Soulseek upgrades,
offsite backup, status page, and instructions for any coding agent.
