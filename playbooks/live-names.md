# Playbook: live-show naming

Used for `tuneup live plan` and `tuneup propose live-names`.

## The rule
One show is one album, named:

    Band · YYYY-MM-DD · Venue, City

- `·` is a middle dot (U+00B7) with a space on each side.
- City: `City, ST` for the US and Canada (state/province code), `City, Country` elsewhere.
- Album artist = the band as billed. Date tag = the full show date.
- All sets of the show belong to the one album, as discs (see sets.md).
- A second, different recording of the same show (another taper, another source) stays a separate
  album, suffixed ` (source 2)`. Never merge two sources into one album.
- Festival sets: `Venue` is the festival (and stage if known): `Bonnaroo, Manchester, TN`.
- Official live releases are not tapes: they keep their official title (they are not renamed).

## Sources, best first
1. **phish.in** (`https://phish.in/YYYY-MM-DD`) for Phish: venue and setlist.
2. **relisten** (`https://relisten.net/<band>/YYYY/MM/DD`): many taping-friendly bands.
3. **archive.org** Live Music Archive item for the tape (`https://archive.org/details/<identifier>`):
   its info file names the venue and often the lineage. The identifier itself is evidence.
4. **setlist.fm** show page.
5. Band-specific databases (e.g. jerrybase for Jerry Garcia).

`tuneup live plan` fills the venue from phish.in or relisten (HIGH, with the URL) or from the folder
name (MEDIUM, "folder name"). Your job: check the MEDIUM rows and every row where the folder name
disagrees with the database, fix venue spelling, and fill missing cities.

## Pitfalls
- Dates in folder names can be wrong. If the setlist on the source page does not match the tracks
  (titles and rough durations), say so in `note` and do not mark HIGH.
- Two shows on one day (early/late) exist: add `(early)`/`(late)` after the venue.
- A venue renamed later: use the name it had on that date.
