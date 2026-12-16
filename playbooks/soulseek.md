# Playbook: Soulseek upgrade verdicts

Used for `proposals/soulseek-swap.tsv` from `tuneup soulseek assemble`.

## Verdicts
- `ok`: decodes, duration within 3 s of the library file (5 s for live), and for FLAC no lossy
  "cliff" in the spectrum. Only these may be swapped.
- `suspect-transcode`: a FLAC with a sharp high-frequency cutoff (see `note`, e.g. `cliff 42 dB at
  16000 Hz`): an MP3 dressed up as FLAC. Never swap. Tell the human, it is a fake.
- `different-source`: a live track whose duration differs by 1.5-5 s. Almost always another taping
  or transfer of the same show: different audio, not an upgrade of the same recording. Skip unless the
  human explicitly wants that source.
- `mismatch`: wrong length or does not decode. Skip.
- `missing`: download or library file not found.

## Quality floor
The library's floor is `quality_floor_kbps` (default 256). An upgrade must be FLAC or an MP3 at or
above the floor. A 192 kbps file is not an upgrade of a 160 kbps file.

## What to show the human
Counts per verdict, every `suspect-transcode` and `different-source` row, and a sample of `ok` rows.
They approve; then `tuneup soulseek swap FILE`. The old file goes to `staging_dir/replaced/` with a
journal entry; `tuneup undo` brings it back. Afterwards: `tuneup replaygain` on those albums,
`tuneup rescan`.

## Etiquette and law
Share something back, keep upload slots open, do not hammer peers (the scheduler caps parallel
peers). What is downloaded is the human's legal responsibility.
