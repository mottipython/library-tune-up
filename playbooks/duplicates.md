# Playbook: duplicates

Used for `tuneup propose duplicates` and `tuneup dupnums`.

## The rule (non-negotiable)
- Two files are copies **only** if their decoded audio is identical (`tuneup` compares an MD5 of the
  decoded audio, so different tags do not matter), or their AcoustID fingerprints are identical and
  durations agree within 1 second.
- Same title, same album, similar duration: **not** proof. Live music repeats song titles constantly;
  two "Jam"s on one night are two performances.
- A proven copy is **never removed**. It goes on its own last disc, `discsubtitle` = `Second copies`,
  so nothing is hidden and nothing is lost. The human may delete copies themselves later; you never do.

## How
- `tuneup propose duplicates` lists proven copies (HIGH, with the hash as evidence).
- `tuneup dupnums FOLDER...` renumbers albums with clashing disc/track numbers: positions from
  MusicBrainz when the files carry its IDs, proven copies to "Second copies", the rest renumbered
  after the last track of their disc. Run with `--dry-run` first and show the human.
- If the human asks you to "clean up duplicates", explain this rule and offer the Second-copies disc.
