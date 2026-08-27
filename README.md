# P1 — Keycloak IAM Lab: Enterprise Identity & Access Management

> **Portfolio context:** This project is part of the [ReneeBuilds Identity & Compliance Platform](https://reneebuilds.com).
> First project in the platform · Next: [P2 — PAM Simulation](https://github.com/ReneeBuildsTech/pam-sim)
> P1 establishes the identity foundation — realm configuration, JML lifecycle automation, and audit schema — that every downstream platform project builds on. The `fintech-lab` realm and Keycloak admin client pattern introduced here are reused directly in GRC P1.

---

## Portfolio Summary

Identity and Access Management is the first control domain in every major compliance framework — and the hardest to get right at scale. P1 implements a production-grade IAM architecture from the ground up: Keycloak 26 runs as a hardened Podman container on RHEL 10 with TLS enforced, PostgreSQL 16 as the backend, and a full Python automation layer handling the Joiner-Mover-Leaver lifecycle against the `fintech-lab` realm. An `iam_audit` PostgreSQL schema with seven compliance SQL queries provides the evidence layer, and a credential report pipeline generates QSA-ready CSV artifacts on demand.

This is not a tutorial deployment. Every configuration decision — PKCE on the OIDC client, SAML 2.0 SP-initiated SSO, brute-force lockout policy, TOTP MFA enforcement — maps to a specific compliance control and is documented with evidence.

**Key capabilities:**
- **Production Keycloak deployment** — TLS enforced; HTTP disabled; PostgreSQL backend; health endpoint on `:9000`
- **`fintech-lab` realm** — isolated tenant with enterprise security policies; OIDC + SAML clients; RBAC
- **JML lifecycle automation** — Python scripts for Joiner provisioning, Mover role transitions, Leaver deprovisioning and session revocation
- **MFA enforcement** — TOTP policy (SHA1, 6-digit, 30s); `CONFIGURE_TOTP` required action on all non-admin users
- **Compliance audit schema** — `iam_audit` PostgreSQL schema; real-time Keycloak event ingestion; seven compliance SQL queries
- **CSV audit reports** — four report types generated on demand; QSA-ready access review artifacts

---

## Threat Model

**Adversary:** An external attacker conducting credential-based attacks against the identity perimeter, or an insider exploiting stale accounts and excessive role assignments that accumulate over time without automated JML enforcement.

**Attack vectors addressed:**
- Brute-force credential attacks — mitigated by 5-failure lockout with 15-minute window; logged to `iam_audit` schema
- Stale account persistence — `kc_deprovision.py` flags and disables accounts inactive >90 days; maps to PCI DSS Req 8.2.6
- Excessive role accumulation — Joiner/Mover workflow enforces role assignment at provisioning; no ad-hoc console grants
- MFA bypass — `CONFIGURE_TOTP` required action blocks login until MFA is enrolled; cannot be skipped
- Session hijack after leaver — `kc_deprovision.py` revokes all active sessions at deprovisioning; not just account disable

**Detection boundary:** P1 detects identity lifecycle violations and authentication anomalies at the Keycloak event layer. It does not provide real-time alerting — events are ingested into PostgreSQL for batch reporting. Real-time alerting on auth failures is introduced in P3 via EventBridge and Bedrock.

**Out of scope:** Privileged credential vaulting (P2), real-time auth failure alerting (P3), and AI-assisted access certification (GRC P1). P1 establishes the identity substrate that all three extend.

---

## Simulated Environment Scope

> **CDE Boundary Definition** *(PCI DSS Req 12.5.2)*

| Scope Element | Simulated Value | Production Equivalent |
|---|---|---|
| Identity boundary | `fintech-lab` Keycloak realm | Entra ID / Okta tenant scoped to CDE workforce identities |
| User population | `alice` · `bob` · `carol` — seeded via `kc_provision.py` | Full employee directory synced via SCIM from HR system of record |
| MFA signal | `CONFIGURE_TOTP` required action — enrollment enforced at login | Phishing-resistant MFA (FIDO2 / passkey) with authenticator assurance level |
| Auth protocols | OIDC (PKCE) + SAML 2.0 SP-initiated SSO | Production SSO federation to CDE-adjacent applications |
| Network boundary | localhost · RHEL 10 VM (Hyper-V) · Podman bridge `keycloak-net` | Internal VPC with PrivateLink; no public Keycloak endpoint |
| Audit schema | `iam_audit` PostgreSQL schema — 3 tables | Dedicated audit database with read-replica for reporting; row-level security |
| Keycloak backend | PostgreSQL 16 (Podman) | Managed RDS PostgreSQL with automated backups and encryption at rest |

**Mock data:** `kc_provision.py` seeds three identities with deliberate variation in MFA enrollment state and role assignment to exercise the full audit query set. Regenerate:

```bash
# Reset and reseed fintech-lab realm
python3 scripts/kc_deprovision.py --disable alice --disable bob --disable carol
python3 scripts/kc_provision.py
python3 scripts/kc_db_ingest.py
```

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                   RHEL 10 Host (Hyper-V)            │
│                                                     │
│  ┌─────────────────┐     ┌─────────────────────┐    │
│  │   Keycloak      │     │    PostgreSQL 16    │    │
│  │   26.2.4        │────►│    keycloak DB      │    │
│  │   HTTPS :8443   │     │    iam_audit schema │    │
│  │   Health :9000  │     │    :5432            │    │
│  └────────┬────────┘     └─────────────────────┘    │
│           │         keycloak-net (Podman bridge)    │
│  ┌────────▼────────────────────────────────────┐    │
│  │           Python Automation Layer           │    │
│  │  kc_provision  kc_audit  kc_deprovision     │    │
│  │  kc_db_ingest  kc_config                    │    │
│  └─────────────────────────────────────────────┘    │
│                                                     │
│  ┌──────────────────────────────────────────────┐   │
│  │              AUDIT LAYER                     │   │
│  │  iam_audit.access_events (Keycloak auth events)│   │
│  │  iam_audit.provisioning_log (RBAC/JML history) │   │
│  │  iam_audit.session_snapshots (session state)   │   │
│  │  data/reports/*.csv (access-review artifacts)  │   │
│  │  7 compliance SQL queries                    │   │
│  └──────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────┘

Transport: TLS (RSA-4096 CA · RSA-2048 server cert · SAN)
Auth:      OIDC (PKCE · JWT role claims) + SAML 2.0 (SP-initiated SSO)
MFA:       TOTP (SHA1 · 6-digit · 30s · CONFIGURE_TOTP required action)
OS:        RHEL 10 · SELinux enforcing · firewalld · non-privileged Podman
```

Compliance controls: PCI DSS v4.0 Req 8.2 · Req 8.3 · Req 8.4 · Req 8.6 · Req 10.2 · NIST AC-2 · IA-2 · IA-5 · AU-2

---

## Component Breakdown

- **Keycloak 26** (`podman run quay.io/keycloak/keycloak:26.2.4`) — production `start` mode; TLS enforced; HTTP disabled; health endpoint on `:9000`; PostgreSQL backend via `keycloak-net` Podman bridge.
- **`fintech-lab` realm** (`config/fintech-lab-export.json`) — isolated tenant; OIDC client (`oidc-web-app`) with PKCE and JWT role claims; SAML 2.0 client (`saml-sp`) with SP-initiated SSO; RBAC roles `finance-analyst`, `finance-admin`, `audit-viewer`; brute-force protection 5 failures → 15-min lockout; TOTP MFA policy.
- **Admin client factory** (`scripts/kc_config.py`) — shared `get_admin_client()` factory with TLS-aware session; imported by all automation scripts; single configuration point for realm targeting.
- **Joiner workflow** (`scripts/kc_provision.py`) — creates users; assigns roles; enforces `CONFIGURE_TOTP` required action; ingests provisioning event to `iam_audit` schema.
- **Audit reporter** (`scripts/kc_audit.py`) — queries Keycloak Admin API for token events, session activity, and role assignments; generates four CSV report types in `data/reports/`.
- **Leaver workflow** (`scripts/kc_deprovision.py`) — disables account; revokes all active sessions (not just disable); flags inactive users >90 days; ingests deprovisioning event to `iam_audit` schema.
- **DB ingestor** (`scripts/kc_db_ingest.py`) — polls Keycloak Admin Events API; ingests to `iam_audit.access_events`; idempotent on event ID.
- **Compliance SQL** (`sql/kc_audit_queries.sql`) — seven queries covering MFA enrollment gaps, inactive accounts, role accumulation, failed authentication patterns, and access review artifacts.
- **Hardening script** (`scripts/harden_keycloak.sh`) — CIS RHEL 10 kernel hardening via `sysctl`; firewalld rules; SELinux verification.

---

## Technology Stack

| Layer | Technology | Justification |
|---|---|---|
| Language | Python 3.12 | `python-keycloak` SDK for Admin API; type hints; consistent runtime across platform |
| IAM platform | Keycloak 26.2.4 | Open-source IdP replicating Okta / Entra ID behavior; OIDC + SAML in single deployment; no vendor licensing |
| Container runtime | Podman 5.8.2 | Rootless containers on RHEL 10; no Docker daemon; SELinux label compatibility via `:Z` volume mounts |
| Identity store | PostgreSQL 16 | Production-equivalent Keycloak backend; avoids embedded H2 limitations; enables `iam_audit` schema co-location |
| Auth protocols | OIDC (PKCE) + SAML 2.0 | PKCE eliminates authorization code interception risk; SAML demonstrates enterprise SSO federation competency |
| TLS | OpenSSL RSA-4096 CA + RSA-2048 server cert | Self-signed CA eliminates third-party dependency; SAN enforces hostname binding |
| MFA | TOTP — `CONFIGURE_TOTP` required action | Enrollment enforced at login; cannot be bypassed; maps directly to GRC P1 certification target |
| OS | RHEL 10 · SELinux enforcing · firewalld | Enterprise-grade hardening baseline; SELinux enforcing adds MAC above DAC; consistent across platform |
| Audit | PostgreSQL `iam_audit` schema | Co-located with Keycloak backend; SQL compliance queries run against live event data |

> **Enterprise equivalent:** This stack replicates the identity foundation of Microsoft Entra ID (realm → tenant, OIDC/SAML federation, RBAC) and SailPoint IdentityNow (JML lifecycle automation, access reviews, CSV audit artifacts) — built on open-source tooling. The `fintech-lab` realm is the direct predecessor of the Entra ID `fintech-lab` tenant configured in the SC-300 project.

---

## Compliance & Security Controls

| Control | Implementation | File | Framework |
|---|---|---|---|
| Unique user IDs | One account per identity; no shared credentials in realm | `scripts/kc_provision.py` | PCI DSS Req 8.2.1 |
| MFA enforcement | `CONFIGURE_TOTP` required action — blocks login until enrolled | `fintech-lab` realm config | PCI DSS Req 8.4.2 |
| Brute-force protection | 5 failures → 15-minute lockout | `fintech-lab` realm config | PCI DSS Req 8.3.4 |
| Inactive account detection | `kc_deprovision.py --audit-inactive --days 90` | `scripts/kc_deprovision.py` | PCI DSS Req 8.2.6 |
| Session revocation on leaver | `kc_deprovision.py` revokes all active sessions at disable | `scripts/kc_deprovision.py` | PCI DSS Req 8.3.7 |
| RBAC role assignment | `finance-analyst` · `finance-admin` · `audit-viewer` — role per job function | `scripts/kc_provision.py` | NIST AC-2 / PCI DSS Req 7.2 |
| JML lifecycle automation | Joiner + Mover + Leaver Python workflows | `scripts/kc_provision.py` · `kc_deprovision.py` | NIST AC-2 |
| Auth event logging | Keycloak Admin Events → `iam_audit.access_events` | `scripts/kc_db_ingest.py` | PCI DSS Req 10.2 / NIST AU-2 |
| Transport encryption | TLS enforced; HTTP disabled on all Keycloak endpoints | `podman run` config | PCI DSS Req 4.2.1 / NIST SC-8 |
| PKCE enforcement | `oidc-web-app` client — PKCE required; no implicit flow | `fintech-lab` realm config | NIST IA-2(12) |
| SELinux enforcing | MAC layer above DAC; verified by `harden_keycloak.sh` | `scripts/harden_keycloak.sh` | CIS RHEL 10 / NIST AC-3(3) |
| TLS private key protection | `keycloak.key` excluded from source control via `.gitignore` | `.gitignore` | NIST SC-12 |
| CSV access review artifacts | `kc_audit.py` — four report types on demand | `scripts/kc_audit.py` | PCI DSS Req 7.2.4 / NIST AC-2 |
| Compliance SQL queries | Seven queries covering MFA gaps, stale accounts, role accumulation | `sql/kc_audit_queries.sql` | PCI DSS Req 8.2 · Req 10.2 |

---

## Regulatory Framework Alignment

| Framework | Control ID | Control Name | Implementation |
|---|---|---|---|
| **PCI DSS v4.0** | Req 7.2 | Access control system | RBAC roles scoped per job function; Joiner workflow enforces assignment at provisioning |
| | Req 7.2.4 | Periodic access reviews | `kc_audit.py` generates CSV access review artifacts on demand; maps to QSA review cycle |
| | Req 8.2.1 | Unique user IDs | One account per identity enforced at `kc_provision.py`; no shared credentials in realm |
| | Req 8.2.6 | Inactive account removal | `kc_deprovision.py --audit-inactive --days 90` flags accounts for deprovisioning |
| | Req 8.3.4 | Lockout policy | 5 failures → 15-minute lockout enforced at realm level |
| | Req 8.3.7 | Session management | Active sessions revoked at leaver deprovisioning — not deferred |
| | Req 8.4.2 | MFA for CDE access | `CONFIGURE_TOTP` required action blocks CDE-scoped login until MFA enrolled |
| | Req 10.2 | Audit log events | Keycloak Admin Events ingested to `iam_audit.access_events` via `kc_db_ingest.py` |
| **NIST SP 800-53 r5** | AC-2 | Account Management | Full JML lifecycle — Joiner, Mover, Leaver — automated via Python scripts |
| | AC-3(3) | Mandatory Access Control | SELinux enforcing mode adds MAC layer above DAC on RHEL 10 host |
| | IA-2 | Identification and Authentication | Unique identity per user; OIDC + SAML federation; TOTP MFA enforcement |
| | IA-2(12) | Acceptance of PIV Credentials | PKCE on OIDC client eliminates authorization code interception |
| | IA-5 | Authenticator Management | TOTP enrollment enforced; cannot be bypassed; rotation of TOTP seeds on re-enrollment |
| | AU-2 | Event Logging | Keycloak Admin Events API → PostgreSQL `iam_audit` schema; seven compliance queries |
| | SC-8 | Transmission Confidentiality | TLS enforced; HTTP listener disabled; SAN binding verified |
| **SOX ITGC** | CC6.1 | Logical Access | RBAC role assignment at provisioning; access review CSV artifacts for audit cycle |
| | CC6.3 | Access Removal | Leaver workflow — session revocation + account disable in single automated execution |
| **ISO 27001:2022** | A.5.16 | Identity Management | Unique user IDs enforced; JML lifecycle automation eliminates manual provisioning gaps |
| | A.8.5 | Secure Authentication | TOTP MFA + PKCE + brute-force lockout — layered authentication controls |

> **QSA Evidence Pointer:** Primary audit artifacts for this project:
> - `data/reports/access_review_YYYYMMDD.csv` — periodic access review artifact; maps to Req 7.2.4
> - `data/reports/mfa_status_YYYYMMDD.csv` — MFA enrollment status per user; maps to Req 8.4.2
> - `data/reports/inactive_users_YYYYMMDD.csv` — accounts flagged for deprovisioning; maps to Req 8.2.6
> - `iam_audit.access_events` PostgreSQL table — authentication event log; maps to Req 10.2
> - `sql/kc_audit_queries.sql` — seven compliance queries executable against live data

---

## Known Limitations & Production Delta

| Limitation | Current State | Production Remediation |
|---|---|---|
| TOTP vs phishing-resistant MFA | TOTP — phishable via real-time proxy attack | FIDO2 / passkey (WebAuthn) enforcement; authenticator assurance level AAL3 |
| Manual realm seeding | Three identities seeded via `kc_provision.py` | SCIM provisioning from HR system of record; automatic JML trigger on HR event |
| Single Keycloak node | Single Podman container — no HA | Keycloak Operator on OpenShift or Kubernetes; active-active cluster with external PostgreSQL |
| Self-signed TLS | Browser certificate warning on admin console | PKI-issued certificate via internal CA or Let's Encrypt with automated renewal |
| Local audit schema | `iam_audit` co-located with Keycloak backend | Dedicated audit database with read-replica; row-level security; shipping to P3 data lake |
| No SIEM integration | Auth events in PostgreSQL only | Ship `iam_audit.access_events` to shared P3 S3 data lake — makes Keycloak auth events queryable alongside Okta and CloudTrail via Athena |
| Mover workflow | Manual role reassignment via `kc_deprovision.py` + `kc_provision.py` | Automated role transition triggered by HR attribute change via SCIM |

---

## AI Security Forward-Link

P1 generates structured identity lifecycle events — provisioning, MFA enrollment, authentication failures, session revocations, and access reviews — stored in the `iam_audit` PostgreSQL schema. In a future iteration, this feeds an **AI-assisted identity hygiene monitoring layer** that:
- Builds **per-identity behavioral baselines** — flagging provisioning anomalies, unusual role accumulation, and MFA enrollment gaps as risk signals rather than binary compliant / non-compliant
- Enables **SIEM cross-correlation** by shipping `iam_audit.access_events` to the P3 S3 data lake — Keycloak auth failures become correlatable with Okta failures, IAM escalation paths (P4), and Config drift (GRC P2) on the same identity via Athena
- Connects directly to GRC P1 — the `fintech-lab` realm users certified in GRC P1 are the same identities provisioned here; historical provisioning data enriches Bedrock certification decisions with lifecycle context

*Platform trajectory: GRC Engineering → Cloud Security Engineering → AI Security Engineering*

---

## Quick Start

**Prerequisites:**
- RHEL 10 with active subscription
- Podman 5.x
- Python 3.12+
- OpenSSL 3.x

```bash
# 1. Clone
git clone https://github.com/ReneeBuildsTech/keycloak-iam-lab.git
cd keycloak-iam-lab

# 2. Configure
cp .env.example .env && chmod 600 .env
# Edit .env with KC_ADMIN_USER, KC_ADMIN_PASSWORD, PG_USER, PG_PASSWORD, PG_DB

# 3. Generate TLS certificates
cd certs
openssl genrsa -out ca.key 4096
openssl req -new -x509 -days 1825 -key ca.key -out ca.crt \
  -subj "/CN=FintechLab-CA/O=Lab/C=US"
openssl genrsa -out keycloak.key 2048
openssl req -new -key keycloak.key -out keycloak.csr \
  -subj "/CN=localhost/O=Lab/C=US"
cat > san.ext << 'EOF'
[SAN]
subjectAltName=DNS:localhost,DNS:keycloak,IP:127.0.0.1
EOF
openssl x509 -req -days 365 -in keycloak.csr \
  -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out keycloak.crt -extfile san.ext -extensions SAN

# 4. Start stack
podman network create keycloak-net
source .env

podman run -d --name kc-postgres --network keycloak-net \
  -e POSTGRES_DB=${PG_DB} -e POSTGRES_USER=${PG_USER} \
  -e POSTGRES_PASSWORD=${PG_PASSWORD} \
  -v ./data/pgdata:/var/lib/postgresql/data:Z \
  -p 5432:5432 docker.io/postgres:16

podman run -d --name keycloak --network keycloak-net \
  -p 8443:8443 -p 9000:9000 \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=${KC_ADMIN_USER} \
  -e KC_BOOTSTRAP_ADMIN_PASSWORD=${KC_ADMIN_PASSWORD} \
  -e KC_DB=postgres \
  -e KC_DB_URL=jdbc:postgresql://kc-postgres:5432/${PG_DB} \
  -e KC_DB_USERNAME=${PG_USER} \
  -e KC_DB_PASSWORD=${PG_PASSWORD} \
  -e KC_HOSTNAME=localhost \
  -e KC_HTTP_ENABLED=false \
  -e KC_HTTPS_CERTIFICATE_FILE=/opt/keycloak/conf/keycloak.crt \
  -e KC_HTTPS_CERTIFICATE_KEY_FILE=/opt/keycloak/conf/keycloak.key \
  -e KC_HEALTH_ENABLED=true \
  -v ./certs/keycloak.crt:/opt/keycloak/conf/keycloak.crt:ro,Z \
  -v ./certs/keycloak.key:/opt/keycloak/conf/keycloak.key:ro,Z \
  quay.io/keycloak/keycloak:26.2.4 start

# 5. Install Python dependencies
pip3 install python-keycloak requests python-dotenv psycopg2-binary --user

# 6. Provision fintech-lab realm
python3 scripts/kc_provision.py
```

---

## Verification

```bash
# Verify Keycloak health
curl -sk https://localhost:9000/health | python3 -m json.tool

# Verify fintech-lab realm is live
curl -sk https://localhost:8443/realms/fintech-lab/.well-known/openid-configuration \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['issuer'])"

# Verify TOTP enforcement on seeded identities
python3 -c "
from scripts.kc_config import get_admin_client
kc = get_admin_client(realm_name='fintech-lab')
for u in kc.get_users({}):
    print(u['username'], u.get('requiredActions', []))
"

# Run audit report
python3 scripts/kc_audit.py
ls -la data/reports/

# Ingest events to PostgreSQL
python3 scripts/kc_db_ingest.py

# Run compliance SQL queries
psql -U ${PG_USER} -d ${PG_DB} -f sql/kc_audit_queries.sql

# Run hardening check
bash scripts/harden_keycloak.sh
```

---

## Repository Structure

```
keycloak-iam-lab/
├── scripts/
│   ├── kc_config.py            # Shared admin client factory — TLS-aware
│   ├── kc_provision.py         # Joiner workflow — create · role assign · MFA enforce
│   ├── kc_audit.py             # Audit report generation — 4 CSV report types
│   ├── kc_deprovision.py       # Leaver workflow — disable · session revoke · inactive audit
│   ├── kc_db_ingest.py         # Keycloak events → PostgreSQL iam_audit schema
│   ├── enforce_totp.py         # Re-enforces CONFIGURE_TOTP on pre-existing users; kc_provision.py sets it at creation for new ones
│   └── harden_keycloak.sh      # CIS RHEL 10 hardening — sysctl · firewalld · SELinux
├── sql/
│   └── kc_audit_queries.sql    # 7 compliance SQL queries — MFA · inactive · RBAC · auth events
├── config/
│   └── fintech-lab-export.json # Realm configuration export — OIDC · SAML · RBAC · MFA
├── certs/
│   ├── ca.crt                  # Self-signed CA certificate (committed — public cert only)
│   ├── keycloak.crt            # Server TLS certificate (committed — public cert only)
│   └── san.ext                 # OpenSSL SAN extension file used to generate keycloak.crt
├── data/
│   ├── pgdata/                 # PostgreSQL volume (gitignored)
│   └── reports/                # Audit CSV reports (gitignored)
├── docs/
│   └── adr/                    # Architecture decision records
│       ├── 0001-podman-over-docker.md
│       ├── 0002-postgresql-over-embedded-h2.md
│       └── 0003-dual-oidc-saml-support.md
├── logs/                       # Runtime logs (gitignored)
├── .env.example                # Safe config template — no secrets
├── .gitignore
├── requirements.txt
├── COMPLIANCE.md               # 52 controls — PCI DSS · SOX · ISO 27001 · NIST · CIS RHEL 10
├── THREAT_MODEL.md             # Expanded threat model — maps to PCI DSS Req 12.2
├── SECURITY_PLUS.md            # CompTIA Security+ SY0-701 domain mapping
├── PLATFORM.md                 # ReneeBuilds platform architecture overview
├── SESSION_JOURNAL.md          # Build log — engineering journal
├── CHANGELOG.md                # Release history
├── CONTRIBUTING.md             # Contribution guidelines
├── LICENSE.md                  # MIT license
└── README.md                   # This file
```

---

## Security Notes

- `keycloak.key` and `ca.key` — TLS private keys excluded via `.gitignore`; never commit
- `.env` — runtime credentials excluded; use `.env.example` as template
- `data/pgdata/` — live PostgreSQL volume excluded; contains credential and event data
- `data/reports/` — audit CSV artifacts excluded; may contain identity data
- Keycloak `start` mode (not `start-dev`) — production hardening enforced at container level
- All containers run non-privileged via Podman rootless mode

---

## Related Projects

| Project | Repo | Relationship |
|---|---|---|
| P2 — PAM Simulation | [ReneeBuildsTech/pam-sim](https://github.com/ReneeBuildsTech/pam-sim) | Downstream — P1 establishes identity layer; P2 adds privileged credential vaulting |
| GRC P1 — Access Certification | [ReneeBuildsTech/grc-access-cert](https://github.com/ReneeBuildsTech/grc-access-cert) | Downstream — `fintech-lab` realm users provisioned here are the identities certified in GRC P1 |
| SC-300 — Multi-Cloud Identity Governance | In progress | Successor — `fintech-lab` Keycloak realm evolves into `fintech-lab` Entra ID tenant; JML patterns introduced here scale to multi-cloud |

- **Author:** [ReneeBuilds.com](https://reneebuilds.com)
- **License:** [MIT](LICENSE.md)
