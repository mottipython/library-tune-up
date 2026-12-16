# Playbook: years (`date` field)

Used for `tuneup propose numbers-years` rows with field `date`.

## The rule
- **Studio albums and compilations of new material:** the year the album was *first* released,
  not the reissue, remaster or CD year you happen to own. A 2011 remaster of a 1973 album gets `1973`.
- **Compilations / best-ofs:** the compilation's own first release year (it is a release of its own).
- **Live releases (official):** the release's first release year, unless the human prefers the
  recording year. Ask once, write their answer in HANDOFF.md, apply it consistently.
- **Live tapes (audience/soundboard, one show):** the full show date, `YYYY-MM-DD`. The live-names
  playbook sets this together with the album name.
- **Demos and archival releases:** if the human prefers recording years (e.g. a 1986 demo released
  in 1998), note both in `note` and let them choose.

## Sources, best first
1. MusicBrainz release group "first release date" (`https://musicbrainz.org/release-group/<id>`).
2. Discogs master release (`https://www.discogs.com/master/<id>`).
3. The artist's or label's own discography page.
4. Wikipedia, only to confirm, never alone for HIGH.

## Confidence
- HIGH: MusicBrainz release group or Discogs master shows that year and the track list matches.
- MEDIUM: the album matches but there are several plausible "originals" (regional releases, a
  different first edition). Say which you picked.
- LOW: inferred (e.g. from the artist's active years). Leave `new` empty unless the human asked
  for best guesses.

## Pitfalls
- A track list that differs from the release you found means it may be a different album: check.
- Same title, different artist ("Greatest Hits") is common; match artist and track list, not title.
- Do not "fix" one track's year inside an album to differ from the others unless it truly is a
  compilation of different years and the human wants per-track years.

## Track numbers (same `numbers-years` file)
- `tracknumber` rows come with a guess from the file name (confidence LOW). Confirm it against the
  release's track list (position and duration) before raising the confidence.
- Clashing numbers inside one album are fixed by `tuneup dupnums`, not by hand.
