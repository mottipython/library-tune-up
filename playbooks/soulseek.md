# Playbook: Soulseek upgrade verdicts

Used for `proposals/soulseek-swap.tsv` from `tuneup soulseek assemble`.

## Verdicts
- `ok`: decodes, duration within 3 s of the library file (5 s for live), and for FLAC no lossy
  "cliff" in the spectrum, and the audio is proven to be the same recording. Only these may be swapped.
- `not-proven`: everything else is fine, but the audio is not proven to be the same recording. The
  `same_recording` column says why. Skip: it is another performance, mix or speed, or cannot be judged.
- `suspect-transcode`: a FLAC with a sharp high-frequency cutoff (see `note`, e.g. `cliff 42 dB at
  16000 Hz`): an MP3 dressed up as FLAC. Never swap. Tell the human, it is a fake.
- `different-source`: a live track whose duration differs by 1.5-5 s. Almost always another taping
  or transfer of the same show: different audio, not an upgrade of the same recording. Skip unless the
  human explicitly wants that source.
- `mismatch`: wrong length or does not decode. Skip.
- `missing`: download or library file not found.

## Same recording
`same_recording` is `yes (score)` or `no: reason`. The score is the share of equal Chromaprint bits in the
worst 10 seconds of the whole track, after lining up the starts (up to 3 s apart). It must reach 0.95.
How that was measured, on copies of real tracks:

| compared | pairs | scores |
|---|---|---|
| same track as MP3 96k to 320k or AAC 128k and up | 105 | 0.975-0.999 |
| same, AAC 64k | 15 | 0.946-0.975 |
| same, 0.4-2.7 s added or cut at the start | 90 | 0.971-0.995 |
| same, 0.05 % / 0.1 % / 1 % faster | 15 each | 0.927-0.948 / 0.881-0.902 / 0.496-0.577 |
| same, 2 s / 5 s replaced by other music | 15 each | 0.849-0.904 / 0.698-0.757 |
| same song from different shows | 277 | 0.412-0.573 |
| same song, studio and live | 41 | 0.410-0.503 |
| different songs of equal length | 298 | 0.402-0.520 |

Mono and stereo mixes of one performance overlap with real matches: most score
0.44-0.93, but one scored 0.955, so a mix that sounds nearly the same can pass.
`swap` compares again and skips what is not proven, whatever the file says. Files from older versions
have no such column and are checked in `swap`. A blank score never means yes.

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
