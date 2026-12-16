# Playbook: genres

Used for `tuneup propose genres` and the genre rows of `tuneup mb lookup`.

## The rule
- At most three genres per album, the same for every track of the album, separated by `; `.
- Source: MusicBrainz genres of the release group, else of the artist (they are community-voted and
  have counts; take the top ones). `tuneup mb lookup` does exactly this and cites the URL.
- Prefer genres the library already uses (consistency beats precision): if the library says
  `Hip-Hop`, do not introduce `Hip Hop`.
- Do not replace a genre the human set by hand unless they ask; propose only for empty or junk
  values (`Other`, `Unknown`, numbers).

## What comes prefilled
`tuneup propose genres` already fills `new` for empty or junk genres where the library itself has an
answer: the most common genre on the same album (MEDIUM), else on the artist's other albums (LOW).
The `evidence` column says which and how many tracks voted. Check LOW rows: an artist's side project
or a covers album can differ. Rows with an empty `new` are yours to research.

## Confidence
HIGH when MusicBrainz has voted genres for that release group or artist; MEDIUM when you inferred
them from the artist's other albums; leave empty otherwise.
