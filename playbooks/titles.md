# Playbook: titles

Used for `tuneup propose titles`: missing titles, junk titles (`track_01`, `01 - Song.mp3`,
underscores), and titles cut at 28-30 characters (old ID3v1 tags hold only 30).

## How
1. Find the release: MusicBrainz release by album + artist + track count, or archive.org for live tapes.
2. Match by position *and* duration (`evidence` already shows the file's duration). A title is only
   HIGH when the position and the duration (within a few seconds) agree.
3. For a cut title, the full title must start with the cut text.
4. For taper file names (`gd77-05-08d1t03`), the real song title comes from that show's setlist
   (archive.org item page, setlist.fm, phish.in, relisten).

## Values
- Official releases: the official title, with the artist's styling (see casing.md).
- Live tapes: the song title only. Segues: `Scarlet Begonias >` is fine if the human likes it; ask once.
- `apply` renames the file to `NN - Title.ext` (or `D-NN - Title.ext` for multi-disc) and moves its
  `.lrc` along.
