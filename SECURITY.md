# Security policy

## Reporting a vulnerability

Please report security problems privately through GitHub: **Security > Report a vulnerability** on
this repository (private vulnerability reporting). Do not open a public issue for them.
You should get a first answer within a week.

## Supported versions

Only the latest release gets fixes.

## What this project does to stay safe

- **No secrets in config or code.** API keys (AcoustID, slskd) are read from environment variables;
  `tuneup.toml`, work files and proposal TSVs are git-ignored. rclone secrets go only to an
  encrypted (crypt) remote.
- **Local only.** The status page and the example slskd/Navidrome setups bind to 127.0.0.1.
- **Untrusted input is constrained.** Proposal TSVs (which may come from an LLM) can only change tags
  of files inside `music_dir`; rows pointing elsewhere are refused. File names built from tags go
  through one sanitiser (`core.clean`). Both parsers are fuzzed with Hypothesis in CI.
- **Nothing is deleted.** Writes are journaled and reversible; audio only ever moves into staging.
- **Outbound requests** go only to the services named in the README (MusicBrainz, Cover Art Archive,
  AcoustID, LRCLIB, phish.in, relisten, your own slskd/Navidrome/ntfy), with a polite rate limit.
- **CI:** ruff, pytest, pip-audit, Snyk (when a `SNYK_TOKEN` secret is set), Dependabot for pip and
  GitHub Actions. GitHub secret scanning and push protection should be enabled on the repository.
