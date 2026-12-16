# Playbook: MusicBrainz IDs

Used for `tuneup mb lookup` and `tuneup propose mb-ids`.

- `tuneup mb lookup` searches each album without IDs, fetches candidate releases (1 request per
  second), matches tracks by position, duration and title, and rates the match. With AcoustID it
  confirms MEDIUM/LOW matches by fingerprint.
- `tuneup mb apply FILE` applies HIGH rows only (after approval).
- Your job: review MEDIUM and LOW rows. Open the release URL, compare track count, order and
  durations. If it is the right release, set `confidence` to HIGH and say why in `note`. If another
  release fits better (a different country edition), put its ID in `new` with that URL.
- Live tapes get only the artist ID and genres; they are not MusicBrainz releases.
