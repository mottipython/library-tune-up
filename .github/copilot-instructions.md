This repository is the library tune-up kit. When asked to work on a user's music library, read and
follow `AGENTS.md` at the repository root first (the loop, the hard rules, approval, undo), and the
matching file in `playbooks/`. Never edit audio files or tags directly; everything goes through the
`tuneup` command, and nothing is applied without the human's explicit approval.

When changing the kit's own code: keep it small and readable, put shared safety logic in
`tuneup/core.py`, and run `ruff check .` and `pytest`.
