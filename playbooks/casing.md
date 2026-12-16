# Playbook: casing and spelling (artist, albumartist, album, title)

Used for `tuneup propose casing`.

## The rule
Follow the **artist's own styling**, as on their official releases and official site:
`k.d. lang`, `of Montreal`, `AC/DC`, `deadmau5`, `The The`, `MGMT`, `Sigur Rós`. Do not force
Title Case onto names that are styled otherwise. When the library has several spellings of the same
artist, propose the official one for all of them.

## Sources
1. The artist's official site or their releases on Bandcamp / label pages.
2. MusicBrainz artist page (the name field follows the artist's styling; check its annotation).
3. Discogs artist page (watch for "(2)" disambiguation suffixes: never copy those into tags).

Cite the URL that shows the styling. HIGH only when an official source shows it.

## Titles and albums
- Use the title as printed on the release, including the artist's own capitalisation and
  punctuation. Straight vs curly apostrophes: keep whatever the library already uses most.
- Do not translate titles. Keep diacritics (`Sigur Rós`, not `Sigur Ros`).
- "feat." credits: keep them where the official title has them; ask the human if unsure.

## Pitfalls
- Two artists can share a name. Check that the albums in the library belong to the artist page you cite.
- `audit` lists "same artist spelled differently": those are normalised-name matches, not proof.
  `The Band` and `Band` may be two different acts. Confirm before proposing a merge.
