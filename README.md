# Keycloak IAM Lab: Enterprise Identity & Access Management

> **Portfolio context:** This project is part of the [ReneeBuilds Identity & Compliance Platform](https://reneebuilds.com).
> This lab establishes the identity foundation that every downstream platform project builds on: realm configuration, JML lifecycle automation and the audit schema. The `fintech-lab` realm and Keycloak admin client pattern introduced here are reused in `grc-access-ai`.

---

## Portfolio Summary

Two threats shape this project: credential-based attacks from outside, and stale accounts and excess role assignments that build up over time when joiner, mover and leaver changes aren't enforced. I built this as a Keycloak lab around both.

Keycloak 26 runs in a Podman container on RHEL 10 with TLS enforced and PostgreSQL 16 as the backend. Python scripts handle the Joiner and Leaver lifecycle against the `fintech-lab` realm (Mover is manual). An `iam_audit` PostgreSQL schema holds the audit data, and `sql/kc_audit_queries.sql` has seven compliance queries; on a database with no login events one of them errored and four returned no rows (see Known Limitations). `kc_audit.py` writes up to four CSV reports on demand and skips a report with no data.

**Key capabilities:**
- **Keycloak deployment** — TLS enforced; plain HTTP disabled on the main listener (`KC_HTTP_ENABLED=false`); PostgreSQL backend; health endpoint on `:9000`
- **`fintech-lab` realm** — isolated tenant; brute-force and TOTP policies; OIDC + SAML clients; RBAC
- **JML lifecycle automation** — Python scripts for Joiner provisioning and Leaver deprovisioning with session revocation; Mover is manual (see Known Limitations)
- **MFA enforcement** — TOTP policy (SHA1, 6-digit, 30s). `kc_provision.py` sets the `CONFIGURE_TOTP` required action at creation and `enforce_totp.py` sets it on existing users, except a user named `admin`. The master-realm admin has no MFA from these scripts (see Known Limitations).
- **Compliance audit schema** — `iam_audit` PostgreSQL schema; batch ingestion of Keycloak login events, admin events and session snapshots by polling the Admin API; seven compliance SQL queries (run status in Known Limitations)
- **CSV audit reports** — up to four report types generated on demand by `kc_audit.py`

---

## Verification Standard

Every change in this repo is held to the same rule: a config that "looks right" isn't verified until it's been proven against a real denial attempt, a real restart, or the exact conditions that broke a prior version of it. RBAC grants and NetworkPolicies get negative-tested, not just applied — the write attempt, the out-of-scope query, and the wrong namespace are actually run and shown to fail, not assumed to fail from the policy text. Version pins get checked against the running image's own content digest, not the version string. When a fix's own first attempt turns out wrong, that's documented as a correction in the build log, not quietly overwritten. Full methodology and the real examples behind it: [ADR-0004](docs/adr/0004-verification-methodology.md).

---

## Threat Model

**Adversary:** An external attacker conducting credential-based attacks against the identity perimeter, or an insider exploiting stale accounts and excessive role assignments that accumulate over time without automated JML enforcement.

**Attack vectors addressed:**
- Brute-force credential attacks — mitigated by a 5-failure lockout configured for 30 minutes; failed logins are ingested to the `iam_audit` schema by `kc_db_ingest.py` (see Known Limitations)
- Stale account persistence — `kc_deprovision.py --audit-inactive` flags accounts whose newest live-session `lastAccess` (or `createdTimestamp` when no session exists) is older than 90 days; `--disable` is a separate flag; maps to PCI DSS Req 8.2.6
- Excessive role accumulation — Joiner workflow assigns roles at provisioning; ad-hoc console grants are not blocked, and role-mapping admin events can be ingested to `iam_audit.provisioning_log` (first 200 admin events per run; see Known Limitations)
- MFA bypass — `CONFIGURE_TOTP` required action set at creation plus an OTP step in the `browser` flow; observed live: the first login of a seeded user presents the authenticator setup screen and later logins prompt for a one-time code (see Known Limitations)
- Session hijack after leaver — `kc_deprovision.py --disable` revokes all active sessions at deprovisioning, not just the account (not when the account is already disabled; see Leaver workflow)

**Detection boundary:** This lab records Keycloak login events, admin events and session snapshots in PostgreSQL for batch reporting with on-demand SQL queries. It does not provide real-time alerting on identity events; alerting on authentication failures is deferred.

**Out of scope:** Privileged credential vaulting (`pam-sim`), real-time auth failure alerting (deferred), and AI-assisted access certification (`grc-access-ai`). This lab establishes the identity substrate that all three extend.

---

## Simulated Environment Scope

> **CDE Boundary Definition** *(PCI DSS Req 12.5.2)*

| Scope Element | Simulated Value | Production Equivalent |
|---|---|---|
| Identity boundary | `fintech-lab` Keycloak realm | Entra ID / Okta tenant scoped to CDE workforce identities |
| User population | `alice.finance` · `bob.admin` · `carol.audit` (seeded via `kc_provision.py`) | Full employee directory synced via SCIM from HR system of record |
| MFA signal | `CONFIGURE_TOTP` required action (enrollment required at login by configuration) | Phishing-resistant MFA (FIDO2 / passkey) with authenticator assurance level |
| Auth protocols | OIDC (PKCE) + SAML 2.0 SP-initiated SSO | Production SSO federation to CDE-adjacent applications |
| Network boundary | ports published on `127.0.0.1` by the Quick Start commands (see Known Limitations for the running lab) · RHEL 10 VM (Hyper-V) · Podman bridge `keycloak-net` | Internal VPC with PrivateLink; no public Keycloak endpoint |
| Audit schema | `iam_audit` PostgreSQL schema — 3 tables | Dedicated audit database with read-replica for reporting; row-level security |
| Keycloak backend | PostgreSQL 16 (Podman) | Managed RDS PostgreSQL with automated backups and encryption at rest |

**Mock data:** `kc_provision.py` seeds three identities with different roles (`alice.finance`: `finance-analyst`, `bob.admin`: `finance-admin`, `carol.audit`: `audit-viewer`), each with the `CONFIGURE_TOTP` required action. Passwords are lab-only literals (see Known Limitations). To re-apply provisioning:

```bash
# Re-apply provisioning to an existing realm
python3 scripts/kc_provision.py
```

`kc_provision.py` skips roles, users and clients that already exist, so it changes no passwords, roles or required actions on existing users. It re-applies the realm security settings and rewrites `config/fintech-lab-export.json`. No script resets the realm. `kc_deprovision.py --disable USERNAME` disables one user per run, and `--remove USERNAME` deletes one user after a confirmation prompt.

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
Auth:      OIDC (PKCE · JWT role claims not decoded) + SAML 2.0 (SP-initiated SSO)
MFA:       TOTP (SHA1 · 6-digit · 30s · CONFIGURE_TOTP required action)
OS:        RHEL 10 · SELinux enforcing · firewalld · Podman containers without --privileged
```

Compliance controls: PCI DSS v4.0 Req 8.2 · Req 8.3 · Req 8.4 · Req 10.2 · NIST AC-2 · IA-2 · IA-5 · AU-2

---

## Component Breakdown

- **Keycloak 26** (`podman run quay.io/keycloak/keycloak:26.2.4`) — `start` mode; TLS enforced; plain HTTP disabled on the main listener (`KC_HTTP_ENABLED=false`); health endpoint on `:9000`; PostgreSQL backend via `keycloak-net` Podman bridge.
- **`fintech-lab` realm** (created manually in the admin console; settings exported to `config/fintech-lab-export.json`) — isolated tenant. `scripts/kc_provision.py` creates the OIDC client (`oidc-web-app`) with PKCE (role claims in tokens not decoded; see Known Limitations), the SAML 2.0 client (`saml-sp`) with SP-initiated SSO, the RBAC roles `finance-analyst`, `finance-admin` and `audit-viewer`, and the three users. Brute-force protection is 5 failures → 30-minute lockout (see Known Limitations), and the realm has a TOTP MFA policy.
- **Admin client factory** (`scripts/kc_config.py`) — shared `get_admin_client()` factory with TLS-aware session; imported by all automation scripts; single configuration point for realm targeting.
- **Joiner workflow** (`scripts/kc_provision.py`) — creates roles, users and both clients; assigns roles; sets the `CONFIGURE_TOTP` required action; applies realm security settings; exports realm settings. The script does not write to `iam_audit`; provisioning reaches `iam_audit.provisioning_log` when `kc_db_ingest.py` ingests the admin events.
- **Audit reporter** (`scripts/kc_audit.py`) — queries the Keycloak Admin API for users with roles, active sessions, login events and admin events; writes `01_users_summary.csv`, `02_active_sessions.csv`, `03_login_events.csv` and `04_admin_events.csv` to `data/reports/` (fixed names, overwritten on each run; a report with no data is not written).
- **Leaver workflow** (`scripts/kc_deprovision.py`) — `--disable` disables an account and revokes its active sessions. `--remove` deletes it after a confirmation prompt. `--audit-inactive --days 90` only reports, using live-session `lastAccess` or `createdTimestamp` and not login history. The script does not write to `iam_audit`; the resulting admin events are ingested by `kc_db_ingest.py`. If the account is already disabled, the script exits before revoking sessions.
- **DB ingestor** (`scripts/kc_db_ingest.py`) — polls the Keycloak Admin API in batch: login events (first 500 events returned, filtered to `LOGIN`, `LOGIN_ERROR`, `LOGOUT`) to `iam_audit.access_events`; admin events (first 200 returned, filtered to resource types `USER` and `REALM_ROLE_MAPPING`) to `iam_audit.provisioning_log`; current sessions to `iam_audit.session_snapshots`. Re-runs insert duplicate rows (see Known Limitations).
- **Compliance SQL** (`sql/kc_audit_queries.sql`) — seven queries: login failures in the last 24 hours; users with 5 or more failures in the last hour; privileged account activity; PCI-scope users with active sessions; segregation of duties; quarterly access review report; daily authentication summary. Run status is in Known Limitations.
- **Hardening script** (`scripts/harden_keycloak.sh`) — uses `sudo` to enable `firewalld`, open `8443/tcp` and write seven `sysctl` settings; logs certificate days remaining, the HTTPS response code, the Keycloak container privileged flag and the SELinux mode (warns when not Enforcing, does not change it). It runs no CIS benchmark check.

---

## Technology Stack

| Layer | Technology | Justification |
|---|---|---|
| Language | Python 3.12 | `python-keycloak` SDK for Admin API; type hints; consistent runtime across platform |
| IAM platform | Keycloak 26.2.4 | Open-source IdP covering the OIDC and SAML parts of what Okta / Entra ID provide; both protocols in one deployment; no vendor licensing |
| Container runtime | Podman 5.8.2 | Rootless containers on RHEL 10; no Docker daemon; SELinux label compatibility via `:Z` volume mounts |
| Identity store | PostgreSQL 16 | PostgreSQL backend instead of embedded H2; lets the `iam_audit` schema sit beside Keycloak's database |
| Auth protocols | OIDC (PKCE) + SAML 2.0 | PKCE mitigates authorization code interception; SAML covers enterprise SSO federation |
| TLS | OpenSSL RSA-4096 CA + RSA-2048 server cert | Self-signed CA, so no third-party dependency; the server certificate has three SAN entries |
| MFA | TOTP (`CONFIGURE_TOTP` required action) | Enrollment required at login by configuration (`CONFIGURE_TOTP` plus an OTP step in the `browser` flow); see Known Limitations |
| OS | RHEL 10 · SELinux enforcing · firewalld | SELinux enforcing adds a MAC layer above DAC; `firewalld` is enabled by `harden_keycloak.sh` |
| Audit | PostgreSQL `iam_audit` schema | Co-located with the Keycloak backend; the compliance SQL queries read the ingested event tables (run status in Known Limitations) |

> **Enterprise equivalent:** This stack covers part of what Microsoft Entra ID does (realm → tenant, OIDC/SAML federation, RBAC) and part of what SailPoint IdentityNow does (JML lifecycle automation, access reviews, CSV audit artifacts), using open-source tooling. An Entra ID tenant equivalent to this realm is deferred (ADR-006 in the `multicloud-identity-governance` repository).

---

## Compliance & Security Controls

| Control | Implementation | File | Framework |
|---|---|---|---|
| Unique user IDs | One account per identity; no shared credentials in realm | `scripts/kc_provision.py` | PCI DSS Req 8.2.1 |
| MFA enforcement | `CONFIGURE_TOTP` required action; prompts for enrollment at first login (observed live) | `scripts/kc_provision.py` · `scripts/enforce_totp.py` | PCI DSS Req 8.4.2 |
| Brute-force protection | 5 failures → 30-minute lockout (see Known Limitations) | `fintech-lab` realm config | PCI DSS Req 8.3.4 |
| Inactive account detection | `kc_deprovision.py --audit-inactive --days 90` reports only; uses live-session `lastAccess` or `createdTimestamp`, not login history | `scripts/kc_deprovision.py` | PCI DSS Req 8.2.6 |
| Access revocation for terminated users | `kc_deprovision.py --disable` disables the account and revokes its active sessions in the same run | `scripts/kc_deprovision.py` | PCI DSS Req 8.2.5 |
| RBAC role assignment | `finance-analyst` · `finance-admin` · `audit-viewer` (role per job function) | `scripts/kc_provision.py` | NIST AC-2 / PCI DSS Req 7.2 |
| JML lifecycle automation | Joiner and Leaver Python workflows; Mover is manual | `scripts/kc_provision.py` · `kc_deprovision.py` | NIST AC-2 |
| Auth event logging | Keycloak login events → `iam_audit.access_events` | `scripts/kc_db_ingest.py` | PCI DSS Req 10.2 / NIST AU-2 |
| Transport encryption | TLS enforced; plain HTTP disabled on the main listener (`KC_HTTP_ENABLED=false`) | `podman run` config | PCI DSS Req 4.2.1 / NIST SC-8 |
| PKCE enforcement | `oidc-web-app` client: PKCE (S256) set; the script does not enable the implicit flow (see Known Limitations) | `scripts/kc_provision.py` | NIST IA-2 |
| SELinux enforcing | MAC layer above DAC; verified by `harden_keycloak.sh` | `scripts/harden_keycloak.sh` | CIS RHEL 10 / NIST AC-3(3) |
| TLS private key protection | `keycloak.key` excluded from source control via `.gitignore` | `.gitignore` | NIST SC-12 |
| CSV access review artifacts | `kc_audit.py`: up to four report types on demand | `scripts/kc_audit.py` | PCI DSS Req 7.2.4 / NIST AC-2 |
| Compliance SQL queries | Seven queries: login failures, repeated failures, privileged activity, PCI-scope sessions, segregation of duties, quarterly access review, daily authentication summary | `sql/kc_audit_queries.sql` | PCI DSS Req 8.2 · Req 10.2 |

---

## Regulatory Framework Alignment

| Framework | Control ID | Control Name | Implementation |
|---|---|---|---|
| **PCI DSS v4.0** | Req 7.2 | Access control system | RBAC roles scoped per job function; Joiner workflow enforces assignment at provisioning |
| | Req 7.2.4 | Periodic access reviews | The `kc_audit.py` user summary CSV lists users with roles on demand; SQL query 6 in `sql/kc_audit_queries.sql` (quarterly access review) returns provisioning rows whose user column can hold IDs (see Known Limitations) |
| | Req 8.2.1 | Unique user IDs | One account per identity enforced at `kc_provision.py`; no shared credentials in realm |
| | Req 8.2.5 | Access revocation for terminated users | `kc_deprovision.py --disable` disables the account and revokes active sessions in the same run |
| | Req 8.2.6 | Inactive account removal | `kc_deprovision.py --audit-inactive --days 90` flags accounts only; `--disable` is a separate step; basis is live-session `lastAccess` or `createdTimestamp` |
| | Req 8.3.4 | Lockout policy | 5 failures → 30-minute lockout enforced at realm level (see Known Limitations) |
| | Req 8.4.2 | MFA for CDE access | `CONFIGURE_TOTP` required action; MFA enrollment required by configuration at CDE-scoped login |
| | Req 10.2 | Audit log events | Keycloak login events ingested to `iam_audit.access_events` and admin events to `iam_audit.provisioning_log` via `kc_db_ingest.py` |
| **NIST SP 800-53 r5** | AC-2 | Account Management | Joiner and Leaver automated via Python scripts; Mover is manual |
| | AC-3(3) | Mandatory Access Control | SELinux enforcing mode adds MAC layer above DAC on RHEL 10 host |
| | IA-2 | Identification and Authentication | Unique identity per user; OIDC + SAML federation; TOTP MFA enforcement; PKCE on the OIDC client mitigates authorization code interception |
| | IA-5 | Authenticator Management | TOTP enrollment required through `CONFIGURE_TOTP` |
| | AU-2 | Event Logging | Keycloak login events, admin events and session snapshots → PostgreSQL `iam_audit` schema; seven compliance queries |
| | SC-8 | Transmission Confidentiality | TLS enforced; plain HTTP disabled on the main listener; server certificate carries SAN entries |
| **SOC 2** | CC6.1 | Logical Access | RBAC role assignment at provisioning; access review CSV artifacts for audit cycle |
| | CC6.3 | Access Removal | Leaver workflow: session revocation and account disable in the same run |
| **ISO 27001:2022** | A.5.16 | Identity Management | Unique user IDs enforced; Joiner and Leaver scripts replace manual steps (Mover is manual) |
| | A.8.5 | Secure Authentication | TOTP MFA, PKCE and the brute-force lockout, as layered authentication controls |

> **QSA Evidence Pointer:** Primary audit artifacts for this project:
> - `sql/kc_audit_queries.sql` query 6 (quarterly access review report) — returns `provisioning_log` rows; the user column can hold IDs (see Known Limitations); maps to Req 7.2.4
> - `data/reports/01_users_summary.csv`, `02_active_sessions.csv`, `03_login_events.csv`, `04_admin_events.csv` — written by `kc_audit.py` with fixed names and overwritten on each run; only reports with data are written
> - `kc_deprovision.py --audit-inactive` console output — accounts flagged for deprovisioning; maps to Req 8.2.6 (no file is written)
> - MFA status — no report file; the Verification section prints `requiredActions` per user (a required action, not an enrollment); maps to Req 8.4.2
> - `iam_audit.access_events` PostgreSQL table — authentication event log; maps to Req 10.2
> - `sql/kc_audit_queries.sql` — seven compliance queries; run status in Known Limitations

---

## Known Limitations & Production Delta

I'd rather list what isn't proven than let the configuration read as complete. The table covers the Keycloak lab and its scripts first, then the Kubernetes work in `k8s/`.

| Limitation | Current State | Production Remediation |
|---|---|---|
| TOTP vs phishing-resistant MFA | TOTP is phishable via real-time proxy attack | FIDO2 / passkey (WebAuthn) enforcement; authenticator assurance level AAL3 |
| Manual realm creation and seeding | Realm created by hand in the admin console and re-tested in a scratch clone whose database a failed first Keycloak start had already initialized; three identities seeded via `kc_provision.py` | SCIM provisioning from HR system of record; automatic JML trigger on HR event |
| Single Keycloak node | Single Podman container — no HA; the Operator-managed Keycloak in `k8s/keycloak/keycloak-cr.yaml` also sets `instances: 1` | Keycloak Operator on OpenShift or Kubernetes; active-active cluster with external PostgreSQL |
| Self-signed TLS | Browser certificate warning on admin console; server certificate expires 2027-06-02 (CA 2031-06-01); a new run of step 3 sets new dates (1825 days for the CA, 365 days for the server certificate) | PKI-issued certificate via internal CA or Let's Encrypt with automated renewal |
| Local audit schema | `iam_audit` co-located with Keycloak backend | Dedicated audit database with read-replica; row-level security; forwarding to a central log store |
| No SIEM integration | Auth events in PostgreSQL only; shipping to a shared data lake is deferred | Ship `iam_audit.access_events` to a central log store or SIEM so Keycloak auth events are queryable alongside other identity and cloud logs |
| Mover workflow | Manual: no script changes roles (`kc_provision.py` skips users that exist); role changes are made in the admin console | Automated role transition triggered by HR attribute change via SCIM |
| Account lockout | 5 failures lock the user; the lockout is configured for 30 minutes (`waitIncrementSeconds` and `maxFailureWaitSeconds` are 1800). In a live test `alice.finance` and `bob.admin` were locked after 5 failures. `bob.admin` was still locked 20 minutes after the last failure and the lock had cleared by 33 minutes. The exact unlock time was not measured. Deliberate failed logins can lock out a known user, and the login page does not show the lock. | Secondary controls such as IP throttling or CAPTCHA; login page that reports the lock to the user |
| MFA coverage | The master-realm admin used by `kc_config.py` has no MFA from these scripts; `enforce_totp.py` skips a user named `admin`; PCI DSS Req 8.4.1 is not checked; skipping the first-login enrollment screen was not tested. | MFA on all administrative access; automated check of administrator MFA state |
| OIDC client grant types | `oidc-web-app` also enables direct access grants, service accounts and authorization services; PKCE and the OTP step that `kc_provision.py` adds (in the `browser` flow) apply to the browser authorization-code flow | Enable only the grant types each client needs; require MFA in every flow that issues tokens |
| Seeded passwords | `kc_provision.py` sets the initial password of each seeded user from a literal in the source; lab use only | Generated or IdP-managed credentials; no credentials in source |
| Event source IPs | Events record Podman network addresses as client IPs | Reverse proxy or load balancer that forwards the client address, with trusted proxy headers in Keycloak |
| Unpinned versions | `requirements.txt` holds version floors (`>=` on all four entries); a scratch install in a virtual environment on 2026-10-25 resolved python-keycloak 7.1.1, python-dotenv 1.2.4, psycopg2-binary 2.9.13 and urllib3 2.8.0, and step 5 was not run as written. The Quick Start uses the floating `postgres:16` tag | Pinned and hash-checked dependencies; image digests |
| Event retention | Keycloak login and admin events expire after 7 days (`eventsExpiration` and `adminEventsExpiration` are 604800 in `config/fintech-lab-export.json`) | Retention set by the audit policy, with events archived outside Keycloak |
| Ingestion re-runs | `kc_db_ingest.py` reads the first 500 events and first 200 admin events the API returns, with no cursor, and inserts them again on each run; no unique constraint exists, so `ON CONFLICT DO NOTHING` never fires | Idempotent ingestion keyed on a unique event identifier with incremental time windows |
| Ingestion field mapping | `provisioning_log.target_username` is the last segment of the admin event resource path (a user ID, `realm` or an action name such as `reset-password`), so query 6 lists those values as users; `target_role` holds the Keycloak resource type (so query 5 cannot match role names), `access_events.pci_scope` is always true and `LOGOUT` events are stored with outcome `FAILURE` | Field mapping reviewed against each SQL query |
| Running lab differs from the Quick Start | In a scratch run, the Quick Start commands published `8443`, `9000` and `5432` on `127.0.0.1`. My running lab is started by systemd user units with a different run command and binds all three ports to the wildcard address; `firewalld` does not list `5432` or `9000`, and a check from another machine on the LAN reached `8443` and not `5432` or `9000`. | One run command for the documented and the running lab; ports published on loopback behind a reverse proxy |
| Key file mode under rootless Podman | Step 3 creates `certs/keycloak.key` at mode 600, which Keycloak, running as a different uid in the rootless mapping, cannot read (exit 1 with `AccessDeniedException` on `/opt/keycloak/conf/keycloak.key`). The Quick Start therefore runs `chmod 644` on the key, which leaves it world-readable on the host; I did not test `--userns=keep-id`. | Key readable only by the Keycloak process, for example through a secrets mount |
| Compliance query run status | I ran the seven queries against a database with no login events: queries 1, 2, 4 and 7 ran and returned 0 rows (not checked against known events), and queries 3 and 6 returned rows. Query 5 failed because it selects `a.username`, which its subquery does not have, and the mapping in the Ingestion field mapping row would keep its `target_role` filters from matching role names even with that fixed. | Fix the query 5 select list and the ingestion mapping, then rerun all seven queries against a database with login events and check them against known events |
| JWT role claims not checked | `scripts/kc_provision.py` creates the realm roles and assigns them to the three seeded users. I did not decode an access token, so I have not checked whether tokens carry role claims. | Decode a token for each seeded user and compare its role claims with the assigned roles |
| Pod security settings in `k8s/` | Only the `grafana` `Deployment` sets a `securityContext` (`fsGroup: 472`); no manifest in `k8s/` sets `runAsNonRoot`, `readOnlyRootFilesystem` or `allowPrivilegeEscalation` | `securityContext` with `runAsNonRoot`, `readOnlyRootFilesystem` and `allowPrivilegeEscalation: false` on each workload |
| Kubernetes image pinning | The 7 images in `k8s/` carry version tags (for example `quay.io/keycloak/keycloak:26.2.4`) and none is pinned by digest | Image digests |
| Static AWS credentials for Alertmanager | `k8s/secrets.env.example` names `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` for the SNS receiver, held in a Kubernetes `Secret`; its comments give the reason as no OIDC federation on the single-node, non-EKS cluster | Short-lived credentials from workload identity where the cluster supports it |
| Infrastructure alerts only | `k8s/prometheus/rules-configmap.yaml` holds one rule, `PodCrashLooping`, limited to the `keycloak` namespace, and `k8s/alertmanager/configmap.yaml` has one receiver, `sns-infra-alerts`; no rule or receiver covers Keycloak failed logins or lockouts | Alert rules on Keycloak identity events, such as repeated login failures and lockouts |
| Alertmanager shared with the `grc-p1` namespace | `k8s/alertmanager/configmap.yaml` and `k8s/alertmanager/network-policy.yaml` describe one Alertmanager in the `keycloak` namespace whose network policy allows ingress from a Prometheus in the `grc-p1` namespace. The manifests for that Prometheus and the live cluster are not in this repository, so the sharing is not checked here | Alerting owned and documented in one place |
| Jenkins container settings | `jenkins/run.sh` starts the container with `--userns=keep-id`, `--group-add keep-groups`, `--security-opt label=disable` and `--network=host`, and mounts the Podman socket and `/run/k3s/containerd/containerd.sock`. `jenkins/containerd/config-v3.toml.tmpl` carries `enable_selinux = false` from the k3s-generated config it copies. The build log (2026-08-21) records the containerd socket as equivalent to root on the node | Build agents without host socket mounts |
| Traefik ingress path to Keycloak | `k8s/README.md` (section "Known gaps carried forward") and `docs/WAVE2_BUILD_LOG.md` record `500` responses through the Traefik ingress path because the certificate SAN does not cover the pod IP that Traefik connects to. `k8s/README.md` lists it as open as of 2026-08-20 | A certificate with a SAN that Traefik can validate, such as a Service DNS name or a wildcard, or TLS terminated differently at Traefik |

---

## AI Security Forward-Link

`iam_audit` holds Keycloak login events, admin events and session snapshots. None of the ideas below is built:
- Per-identity baselines, so provisioning anomalies, unusual role accumulation and MFA enrollment gaps show up as risk signals rather than pass or fail.
- Shipping `iam_audit.access_events` to the shared S3 data lake, so Keycloak auth failures can be correlated with Okta failures, IAM escalation paths (`iam-auditor-ai`) and Config drift (`grc-compliance-monitor`) on the same identity via Athena. This is deferred (see Known Limitations).
- Using provisioning history as context for `grc-access-ai` certification decisions. The `fintech-lab` realm users certified in `grc-access-ai` are the same identities provisioned here.

*Platform trajectory: GRC Engineering → Cloud Security Engineering → AI Security Engineering*

---

## Quick Start

**Prerequisites:**
- RHEL 10 with active subscription
- Podman 5.x
- Python 3.12+
- OpenSSL 3.x
- `psql` (PostgreSQL client)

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
cd ..
mkdir -p data/pgdata
# Keycloak runs as a different uid in the rootless mapping and cannot read a mode 600 key (see Known Limitations)
chmod 644 certs/keycloak.key

# 4. Start stack
podman network create keycloak-net
source .env

podman run -d --name kc-postgres --network keycloak-net \
  -e POSTGRES_DB=${PG_DB} -e POSTGRES_USER=${PG_USER} \
  -e POSTGRES_PASSWORD=${PG_PASSWORD} \
  -v ./data/pgdata:/var/lib/postgresql/data:Z \
  -p 127.0.0.1:5432:5432 docker.io/postgres:16

podman run -d --name keycloak --network keycloak-net \
  -p 127.0.0.1:8443:8443 -p 127.0.0.1:9000:9000 \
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
pip3 install -r requirements.txt

# 6. Create the fintech-lab realm manually
# Sign in to the admin console at https://127.0.0.1:8443 and create a realm named fintech-lab

# 7. Provision roles, clients and users
python3 scripts/kc_provision.py

# 8. Create the iam_audit schema (run once, in a database with no iam_audit schema; prompts for the database password)
psql -h 127.0.0.1 -U ${PG_USER} -d ${PG_DB} -f sql/kc_audit_schema.sql
```

No script creates the realm (see Known Limitations). On RHEL 10, Firefox resolved `localhost` to `::1` first while the containers publish IPv4 only (not re-checked). Open the admin console at `https://127.0.0.1:8443`, which redirects to `https://localhost:8443/admin/`. From a browser on another machine, step 6 needs an SSH tunnel with local port 8443 because of that redirect, and the browser shows the unknown-issuer warning described in the Self-signed TLS row of Known Limitations. Creating the realm needs only its name. Running the schema file a second time fails because the schema already exists.

`psql` in step 8 and in Verification prompts for the database password. It reads `PGPASSWORD`, and the values in `.env` are not exported to the shell. Both passwords are fixed at the first start of each container: PostgreSQL sets the `PG_USER` password once, and the Keycloak bootstrap admin password (`KC_ADMIN_PASSWORD`) applies only when the master realm is first created. Editing `.env` afterwards makes `psql` fail authentication and the Python scripts receive 401.

Step 3 overwrites the committed `certs/ca.crt` and `certs/keycloak.crt`, and step 7 rewrites `config/fintech-lab-export.json`, so the work tree shows all three as modified after the Quick Start.

---

## Verification

```bash
# Verify Keycloak health (HTTPS only under the Quick Start commands; plain HTTP gets no reply)
curl -sk https://localhost:9000/health | python3 -m json.tool

# Verify fintech-lab realm is live (prints the issuer, https://localhost:8443/realms/fintech-lab)
curl -sk https://localhost:8443/realms/fintech-lab/.well-known/openid-configuration \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['issuer'])"

# List the required actions of the seeded users (CONFIGURE_TOTP is expected; a required action is not an enrollment)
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

# Load PG_USER and PG_DB for the psql line below (not needed if the shell from step 4 is still open)
source .env

# Run compliance SQL queries (prompts for the database password)
psql -h 127.0.0.1 -U ${PG_USER} -d ${PG_DB} -f sql/kc_audit_queries.sql

# Apply hardening and log checks (uses sudo; changes firewalld and sysctl settings)
bash scripts/harden_keycloak.sh
```

---

## Kubernetes Work

The Podman lab above is the primary deployment. `k8s/README.md` describes a second, disposable deployment on a k3s cluster on the same VM and states that the Podman containers and the `fintech-lab` realm are untouched.

**K8s Wave 1** is the foundation described in `k8s/README.md`: the Keycloak Operator resource in `k8s/keycloak/keycloak-cr.yaml`, a hand-rolled PostgreSQL `StatefulSet`, a standalone Prometheus `Deployment` and a Grafana `Deployment`, plus a disposable `fintech-lab-rehearsal` realm.

**K8s Wave 2** is the follow-on work recorded in `docs/WAVE2_BUILD_LOG.md`. It adds `kube-state-metrics`, an Alertmanager with one SNS receiver, one Prometheus rule, two `NetworkPolicy` manifests, a read-only PostgreSQL role for Grafana, a `ServiceAccount` for the Keycloak pod, and the Jenkins container files in `jenkins/`.

What the manifests in `k8s/` define:

- 7 workload manifests: 4 `Deployment` (`alertmanager`, `grafana`, `kube-state-metrics`, `prometheus`), 1 `StatefulSet` (`postgres`), 1 Keycloak Operator `Keycloak` resource and 1 `Pod` (`kc-toolbox`)
- 2 `NetworkPolicy` manifests in the `keycloak` namespace: `k8s/keycloak/network-policy.yaml` (egress only) and `k8s/alertmanager/network-policy.yaml`
- 1 Prometheus rule (`PodCrashLooping` in `k8s/prometheus/rules-configmap.yaml`) and 1 Alertmanager receiver (`sns-infra-alerts` in `k8s/alertmanager/configmap.yaml`)

Caveats for this work are in Known Limitations above. The "Known gaps carried forward" section of [k8s/README.md](k8s/README.md) lists gaps found during the build.

### Kubernetes Verification Status

Each row carries its evidence: "manifest only" means the manifests define it, "recorded in build log" means `docs/WAVE2_BUILD_LOG.md` records the result on the date shown, and "not verified" means neither.

| Claim | Evidence | Source |
|---|---|---|
| The `keycloak` namespace holds manifests for Keycloak, PostgreSQL, Prometheus, Grafana, `kube-state-metrics` and Alertmanager | manifest only | `k8s/` |
| Keycloak ingress is limited to Traefik (`https`) and the `keycloak` namespace Prometheus (`management`), and Keycloak egress to PostgreSQL and DNS. A pod outside those selectors could not reach either port (recorded as `HTTP 000`) | recorded in build log, 2026-08-20 | `k8s/keycloak/keycloak-cr.yaml`, `k8s/keycloak/network-policy.yaml`, `docs/WAVE2_BUILD_LOG.md` |
| Grafana read PostgreSQL through a read-only role, `grafana_readonly` | recorded in build log, 2026-08-20 | `k8s/postgres/grafana-readonly-role.sql`, `docs/WAVE2_BUILD_LOG.md` |
| The Keycloak pod ran under its own `ServiceAccount` with `get`, `list` and `watch` on pods | recorded in build log, 2026-08-21 | `k8s/keycloak/rbac.yaml`, `docs/WAVE2_BUILD_LOG.md` |
| Three event-type breakdown panels were added to the Grafana dashboard | recorded in build log, 2026-08-21 | `k8s/grafana/dashboard.json`, `docs/WAVE2_BUILD_LOG.md` |
| A deliberately crash-looping test pod produced an alert that reached SNS: rule `pending`, then `firing` at 19:25:07Z, routed by Alertmanager to `sns-infra-alerts`, with CloudWatch SNS metrics showing 1 published, 1 delivered, 0 failed. The log states email delivery from the SNS metric alone and records no receipt in a mailbox. The test pod ran in the `grc-p1` namespace, and the log attributes the rule that fired to the Prometheus of the `grc-p1` namespace | recorded in build log, 2026-08-20 | `docs/WAVE2_BUILD_LOG.md` |
| This repository's `PodCrashLooping` rule, limited to the `keycloak` namespace, fires on a crash-looping pod in that namespace (the firing recorded in the row above was in the `grc-p1` namespace) | not verified | `k8s/prometheus/rules-configmap.yaml`, `docs/WAVE2_BUILD_LOG.md` |
| Jenkins build 16 passed the Lint, Test, Build and Deploy stages in the non-root container, with a kubeconfig scoped to a `ServiceAccount` | recorded in build log, 2026-08-21 | `jenkins/run.sh`, `docs/WAVE2_BUILD_LOG.md` |
| Requests through the Traefik ingress path to Keycloak returned `500`; see the Traefik row in Known Limitations | recorded in build log, 2026-08-20 | `k8s/README.md`, `docs/WAVE2_BUILD_LOG.md` |
| The cluster matches these manifests today | not verified | n/a |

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
│   └── harden_keycloak.sh      # sysctl settings · firewalld · TLS and SELinux logging (uses sudo)
├── sql/
│   ├── kc_audit_schema.sql     # iam_audit schema, structure only (3 tables)
│   └── kc_audit_queries.sql    # 7 compliance SQL queries — auth events · privileged activity · sessions · SoD · access review
├── config/
│   └── fintech-lab-export.json # Realm settings export — no users, clients or roles; rewritten by kc_provision.py
├── certs/
│   ├── ca.crt                  # Self-signed CA certificate (committed; public cert only)
│   ├── keycloak.crt            # Server TLS certificate (committed; public cert only)
│   └── san.ext                 # OpenSSL SAN extension file used to generate keycloak.crt
├── data/
│   ├── pgdata/                 # PostgreSQL volume (gitignored)
│   └── reports/                # Audit CSV reports (gitignored)
├── docs/
│   ├── WAVE2_BUILD_LOG.md      # K8s Wave 2 build log
│   └── adr/                    # Architecture decision records
│       ├── 0001-podman-over-docker.md
│       ├── 0002-postgresql-over-embedded-h2.md
│       └── 0003-dual-oidc-saml-support.md
├── k8s/                        # K8s Wave 1 and Wave 2 manifests; see k8s/README.md
├── jenkins/                    # Jenkins container: Dockerfile, run.sh, containerd config template
├── logs/                       # Runtime logs (gitignored)
├── .env.example                # Safe config template — no secrets
├── .gitignore
├── requirements.txt
├── COMPLIANCE.md               # 52 controls — PCI DSS · SOC 2 · ISO 27001 · NIST · CIS RHEL 10
├── THREAT_MODEL.md             # Expanded threat model — maps to PCI DSS Req 12.3
├── SECURITY_PLUS.md            # CompTIA Security+ SY0-701 domain mapping
├── PLATFORM.md                 # ReneeBuilds platform architecture overview
├── SESSION_JOURNAL.md          # Build log — engineering journal
├── CHANGELOG.md                # Release history
├── CONTRIBUTING.md             # Contribution guidelines
├── LICENSE.md                  # MIT license
└── README.md                   # This file
```

---

## Architecture Decision Records

| ADR | Decision |
|---|---|
| [0001](docs/adr/0001-podman-over-docker.md) | Podman over Docker |
| [0002](docs/adr/0002-postgresql-over-embedded-h2.md) | PostgreSQL over the embedded H2 database |
| [0003](docs/adr/0003-dual-oidc-saml-support.md) | Dual OIDC and SAML support |
| [0004](docs/adr/0004-verification-methodology.md) | Verification methodology |

## Security Notes

- `keycloak.key` and `ca.key` — TLS private keys excluded via `.gitignore`; never commit
- `.env` — runtime credentials excluded; use `.env.example` as template
- `data/pgdata/` — live PostgreSQL volume excluded; contains credential and event data
- `data/reports/` — audit CSV artifacts excluded; may contain identity data
- Keycloak runs in `start` mode, not `start-dev`
- The `kc-postgres` and `keycloak` containers in the Quick Start run without `--privileged`

---

## Related Projects

| Project | Repo | Relationship |
|---|---|---|
| PAM Simulation | [ReneeBuildsTech/pam-sim](https://github.com/ReneeBuildsTech/pam-sim) | Downstream — this lab establishes the identity layer; `pam-sim` adds privileged credential vaulting |
| Access Certification | [ReneeBuildsTech/grc-access-ai](https://github.com/ReneeBuildsTech/grc-access-ai) | Downstream — `fintech-lab` realm users provisioned here are the identities certified in `grc-access-ai` |
| MIG (multicloud-identity-governance) | [ReneeBuildsTech/multicloud-identity-governance](https://github.com/ReneeBuildsTech/multicloud-identity-governance) | Successor — Entra ID tenant work is deferred (ADR-006 in that repository) |

- **Author:** [ReneeBuilds.com](https://reneebuilds.com)
- **License:** [MIT](LICENSE.md)
