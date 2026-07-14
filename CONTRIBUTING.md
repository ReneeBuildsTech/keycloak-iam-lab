# Contributing — Keycloak IAM Lab

This is a portfolio project maintained by a single operator. External contributions are welcome but scope is intentionally narrow.

---

## What's in scope

- Bug fixes in `scripts/kc_provision.py`, `scripts/kc_audit.py`, `scripts/kc_deprovision.py`, or `scripts/kc_db_ingest.py`
- Additional compliance SQL queries in `sql/kc_audit_queries.sql`
- Improvements to the realm hardening script (`scripts/harden_keycloak.sh`)
- Documentation corrections

## What's out of scope

- Changes to the `fintech-lab` realm export (`config/fintech-lab-export.json`) without a corresponding compliance mapping update
- Dependency upgrades without accompanying test evidence
- New identity provider integrations not aligned with the existing Keycloak-only scope
- Changes to the `iam_audit` PostgreSQL schema without a corresponding migration script
- Modifications to TLS certificate generation without documented SAN validation

---

## Process

1. Open an issue describing the change before submitting a PR
2. Fork the repo and create a branch from `main`
3. Keep changes minimal and focused — one concern per PR
4. Do not commit `.env`, `data/pgdata/`, or any file under `data/reports/`
5. Open a pull request against `main` with a clear description of what changed and why

---

## Local Setup

```bash
git clone https://github.com/ReneeBuildsTech/keycloak-iam-lab.git
cd keycloak-iam-lab
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
podman network create keycloak-net
# See README.md for full Keycloak + PostgreSQL container startup sequence
```

---

## Code Style

- Python: follow PEP 8; 4-space indentation; descriptive variable names
- No `print` statements in library modules — use `logging`; print only in smoke test scripts and CLI entry points
- All scripts must explicitly pass `realm_name='fintech-lab'` when calling `get_admin_client()` — never rely on the `master` realm default
- All Podman volume mounts must include the `:Z` SELinux label flag

---

## Author

[ReneeBuilds.com](https://reneebuilds.com) — [GitHub: ReneeBuildsTech](https://github.com/ReneeBuildsTech)
