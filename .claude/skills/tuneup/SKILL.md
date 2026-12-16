---
name: tuneup
description: Clean up a music library with the tuneup kit (audit, proposals with evidence, human approval, apply, undo). Use when the user asks to tune up, clean up, fix tags, name live shows, find covers, or upgrade low-bitrate tracks in their music library.
---

1. Read `AGENTS.md` at the repository root in full. It is the authority; this skill only points to it.
2. Run `tuneup doctor` and walk the user through anything missing, asking before each install.
3. Read `<work_dir>/HANDOFF.md` and `tuneup history` to pick up where things stand.
4. Follow the loop in AGENTS.md, one kind of fix at a time, with the matching `playbooks/<kind>.md`.
5. Never apply without the user's explicit approval of those rows. Update HANDOFF.md and
   `tuneup note` as you go.
