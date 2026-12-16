# Playbook: shows held twice

Used for `tuneup merge-shows plan`. The planner already proved the audio is the same for every row;
your job is to check the edge cases before the human approves.

## What each row says
- `main`: the copy whose tags and file name win (the folder without a "(source 2)"-style suffix,
  else the one with more tracks).
- `other`: the second copy. `keep`: the file that stays (FLAC over lossy, then higher bitrate).
- `similarity`: 1.000 for identical decoded audio, else the Chromaprint score (above 0.85).
- `note`: `TITLES DIFFER` when the two copies name the track differently.

## Rules
- Approve rows with HIGH confidence and no note after a quick look.
- `TITLES DIFFER` rows: the audio matched, so one copy is usually mislabelled (segues are the common
  case: "Song A > Song B" split differently). Look at both setlists; approve only if the main copy's
  title is right, otherwise fix the title first with `tuneup propose titles` and plan again.
- MEDIUM rows (0.85 to 0.95): fine for different encodings of one taping. If the two folders are
  different tapers (audience vs soundboard), they are not the same recording: leave unapproved.
- Never approve a row only because the names match. A show held twice with different audio is two
  recordings and both stay.
- After apply, ReplayGain is redone if rsgain is installed, and the second folder is gone once
  empty (leftovers such as taper notes go to staging). Then `tuneup audit --accept`.
