# Playbook: mystery tracks

Used for `tuneup propose mystery-tracks`: tracks with an unknown or empty artist, title or album.

## Order of evidence (stop at the first that settles it)
1. **AcoustID fingerprint.** With `fpcalc` installed and `ACOUSTID_KEY` set, the `evidence` column
   already holds the best match (`Artist - Title (score) URL`). A score of 0.9+ that agrees with the
   duration is HIGH. Only the fingerprint is sent, nothing else.
2. **Duration + context.** The folder, neighbouring tracks, the original file name, embedded comments.
   A track in a dated live folder is a song from that show's setlist; the duration narrows it down.
3. **Listening.** If you cannot listen, ask the human for the lyrics they hear or to describe it.

## Values
- Fill `artist`, `title` and `album` rows together; leave all three empty if unsure.
- If it turns out to belong to another album in the library, say so in `note`: moving it is a
  separate step (the human decides).
- Never mark something HIGH because the name "looks like" a known song.
