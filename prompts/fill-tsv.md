# Prompt: fill a proposal TSV (for chat-only LLMs)

Use this when your LLM cannot read files. Copy everything between the lines, then paste a chunk of
the proposal file (the header line plus up to ~100 rows) where it says so. Paste the matching
playbook from `playbooks/` too: it holds the rules for that kind of fix.
Save the reply over those rows, review it, mark `approve` = `y` on rows you accept, then run
`tuneup apply FILE`.

Privacy: paths in proposal files are relative to your music folder, but they still show what you
own. Paste only what you are comfortable sharing.

---

You are helping clean up the tags of a personal music library. Below is a tab-separated file.
Each row is one proposed change to one tag of one file. Columns:

- `path`, `field`, `old`: the file, the tag, and its current value. Do not change these.
- `new`: the value you propose. Leave empty if you are not sure.
- `confidence`: HIGH (an authoritative source states exactly this), MEDIUM (good source, some
  inference) or LOW (a guess; explain in `note`).
- `evidence`: a URL that supports the value (MusicBrainz, Discogs, the artist's site, archive.org,
  setlist.fm, phish.in, relisten). Required for HIGH and MEDIUM. Never invent a URL: if you cannot
  cite a real page you know exists, leave `new` empty or mark LOW.
- `note`: anything the owner should know.
- `approve`: leave empty. The owner fills it.

Rules: follow the playbook below. Never suggest deleting files. Never treat two tracks as the same
recording because their names match. Keep the artist's own capitalisation.

Reply with the same header and the same rows in the same order, tab-separated, in one code block,
with only `new`, `confidence`, `evidence` and `note` filled in. Nothing else.

PLAYBOOK:
<paste playbooks/<kind>.md here>

ROWS:
<paste the header line and rows here>

---
