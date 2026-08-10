# ADR-0002: PostgreSQL over embedded H2 for the Keycloak backend

**Status:** Accepted

## Context

Keycloak ships with an embedded H2 database by default, which is sufficient for a pure quickstart demo but isn't representative of how Keycloak is actually deployed in production, and doesn't give this project anywhere sensible to co-locate the `iam_audit` compliance schema.

## Decision

Run PostgreSQL 16 as a separate container on the same `keycloak-net` Podman bridge, and point Keycloak's `start` mode at it explicitly, rather than using the embedded H2 default. The `iam_audit` schema (used by `kc_db_ingest.py` and the compliance SQL queries) lives in the same PostgreSQL instance, in a separate schema from Keycloak's own realm tables.

## Consequences

- Matches how Keycloak is actually deployed in production (H2 is explicitly unsupported for production use by the Keycloak project itself) — this project demonstrates the real deployment shape, not the toy default.
- Enables the `iam_audit` schema to live alongside Keycloak's own data with a single connection story, rather than standing up a second database engine just for audit ingestion.
- Adds a second container and a bit more Quick Start ceremony (network, credentials, `PG_PASSWORD` in `.env`) versus the zero-config H2 path — an intentional tradeoff, since the whole point of this project is to demonstrate a production-equivalent identity stack, not the fastest possible demo.
- Co-locating `iam_audit` on the same PostgreSQL instance as Keycloak's realm data means a single host/credential compromise can reach both — acknowledged in `THREAT_MODEL.md` §3 as a trust-boundary tradeoff, with a dedicated audit database/read-replica listed as the production remediation in README's Known Limitations table.
