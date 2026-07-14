## [Unreleased]

- Real internal IP address (`<internal-host-ip>`) redacted from `SESSION_JOURNAL.md` (3 occurrences) — found during a second, prose-pattern-based sweep after the original keyword-based scan missed it; same IP had already been found and scrubbed from a different repo (`grc-access-cert`) earlier in the audit. Scrubbed from full git history via `git filter-repo`; verified via independent fresh clone.


### Security
- `SESSION_JOURNAL.md` — 5 plaintext credentials redacted (two admin passwords, a test-user password pair caught on follow-up sweep, and an OIDC client secret); scrubbed from full git history via `git filter-repo`; verified clean via independent fresh clone
- `.env` confirmed never committed, properly gitignored
- Keycloak realm export (`fintech-lab-export.json`) swept for live client secrets — confirmed clean

### Fixed
- `README.md` tracking anomaly — file showed as untracked despite prior commit history; confirmed content byte-identical (likely an earlier `git rm --cached`), tracking restored with no content loss
- `scripts/enforce_totp.py` — confirmed finished, committed, and pushed


### Changed
- Default branch renamed from `master` to `main`; old `master` branch deleted from remote

