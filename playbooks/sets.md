# Playbook: sets and discs

Used for `tuneup propose sets` and the set rows from `tuneup live plan`.

## The rule
- Each set of a show is a disc: `discnumber` = `N/TOTAL`, `discsubtitle` = `Set I`, `Set II`,
  `Set III`, `Encore` (an encore after the last set may be its own disc or part of the last set:
  follow the source's setlist; ask the human once which they prefer).
- `tracknumber` restarts at 1 on each disc, in the order played.
- Soundchecks, tuning and banter stay where they occur in the recording.
- Files proven to be second copies go on a last disc `Second copies` (see duplicates.md).

## How
1. Get the setlist with set boundaries (phish.in, relisten, archive.org, setlist.fm).
2. Map tracks by order and title; durations confirm long jams. Cite the setlist URL.
3. When the tape's track split differs from the setlist (one file holds two songs), keep the file
   as one track in the set it starts in and say so in `note`.
