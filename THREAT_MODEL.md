# Threat Model — Keycloak IAM Lab

This document is the expanded threat model referenced from the README's "Threat Model" summary and "Simulated Environment Scope" section. It exists to support PCI DSS v4.0 **Req 12.3** (risks to the cardholder data environment formally identified, evaluated and managed) with a documented, repeatable analysis rather than an informal description — the README section is the summary; this is the underlying analysis.

---

## 1. Scope and assets

**In scope:**

| Asset | Description | Sensitivity |
|---|---|---|
| Keycloak admin credentials | `KC_ADMIN_USER`/`KC_ADMIN_PASSWORD` — full realm and server administration | Critical — full compromise of the identity provider |
| `fintech-lab` realm identities | Provisioned users' passwords, TOTP seeds, session tokens | High — direct impersonation of a real identity |
| OIDC/SAML client secrets | `oidc-web-app` and `saml-sp` client configuration (defined in `scripts/kc_provision.py`; the realm export holds no clients) | High — enables forging tokens/assertions as a trusted relying party |
| TLS private key (`keycloak.key`) | RSA-2048 server key for the HTTPS listener | High — enables MITM/impersonation of the Keycloak endpoint |
| `iam_audit` PostgreSQL schema | `access_events`, `provisioning_log`, `session_snapshots` tables | Medium — integrity matters more than confidentiality; some auth metadata is sensitive |
| CSV audit-review artifacts (`data/reports/*.csv`) | Access review, MFA status, inactive-user, admin-event exports | Medium-High — contains real usernames and identity metadata; gitignored, never meant to leave the host |
| `PG_PASSWORD` / PostgreSQL credentials | Database access for the audit schema | High — grants read/write to the entire audit trail |

**Out of scope** (see README's Known Limitations & Production Delta table for the production remediation path for each):
- Phishing-resistant MFA (TOTP is used here, not FIDO2/WebAuthn) — a deliberate lab simplification
- High availability / multi-node Keycloak — single Podman container by design
- Real-time SIEM alerting — this repo ingests to PostgreSQL for batch reporting only
- Network-layer intrusion detection upstream of the RHEL 10 host

---

## 2. Actors

| Actor | Capability |
|---|---|
| **External attacker (credential-based)** | No initial access; attempts brute-force or credential-stuffing against the Keycloak login endpoint over the network |
| **External attacker (network path)** | Could attempt to intercept traffic to `:8443` if not on the same trust boundary — see §3 |
| **Insider with a provisioned identity** | Holds legitimate credentials for one of the three seeded roles (`finance-analyst`, `finance-admin`, `audit-viewer`); motive would be privilege escalation or access retention past deprovisioning |
| **Insider with Keycloak admin access** | Highest-privilege actor in scope; can create/modify/delete any realm object |
| **Local unprivileged process** | Runs as an unprivileged user on the RHEL 10 host; can read only what its user can read (not root-owned files, not the Podman-isolated container filesystem) |
| **Auditor/reviewer** | Reads CSV reports and `iam_audit` tables; should not be able to write to the realm or the audit schema |

---

## 3. Trust boundaries

```
┌───────────────────────────── RHEL 10 Host ─────────────────────────────┐
│                                                                          │
│           keycloak-net (Podman bridge, rootless)                       │
│   ┌──────────────────┐   TLS :8443    ┌───────────────────────┐        │
│   │  Browser / OIDC   │───────────────▶│  Keycloak 26.2.4       │        │
│   │  or SAML client   │◀───────────────│  (rootless Podman)     │        │
│   └──────────────────┘   JWT / SAML    └──────────┬─────────────┘        │
│                            assertion              │ internal bridge     │
│                                                    ▼                     │
│                                          ┌───────────────────────┐      │
│                                          │  PostgreSQL 16         │      │
│                                          │  keycloak DB + iam_audit│     │
│                                          └───────────────────────┘      │
│                                                                          │
│   ┌──────────────────┐                                                  │
│   │ Python automation │── Admin API (HTTPS, admin creds) ──▶ Keycloak   │
│   │ kc_provision /    │── psycopg2 (PG_PASSWORD) ──────────▶ PostgreSQL │
│   │ kc_audit /        │                                                 │
│   │ kc_deprovision /   │                                                │
│   │ kc_db_ingest      │                                                 │
│   └──────────────────┘                                                  │
└──────────────────────────────────────────────────────────────────────────┘
```

The **outermost trust boundary is the RHEL 10 host** — Keycloak's HTTPS listener is the only network-reachable surface, and it requires valid credentials or a valid OIDC/SAML flow to do anything privileged. The **inner boundary is the Podman rootless bridge (`keycloak-net`)**: Keycloak and PostgreSQL communicate over this internal bridge, not the host's public interface, so a network attacker who hasn't already compromised the host cannot reach PostgreSQL directly. The **third boundary is admin vs. realm-user**: the Python automation layer holds Keycloak *admin* credentials and direct PostgreSQL credentials — compromising any one of the five automation scripts is equivalent to compromising the admin boundary, which is a materially larger blast radius than compromising a single provisioned identity.

---

## 4. STRIDE analysis

| Component | Spoofing | Tampering | Repudiation | Info Disclosure | DoS | Elevation of Privilege |
|---|---|---|---|---|---|---|
| **Keycloak auth endpoint** | PKCE (S256) on `oidc-web-app` mitigates authorization-code interception in the authorization-code flow; the same client also enables direct access grants and service accounts, which PKCE does not cover; SAML SP-initiated SSO with a registered SP prevents an arbitrary party from posing as the client | TLS enforced, HTTP disabled — a network attacker on-path cannot silently rewrite login traffic without triggering a certificate mismatch | Login events (first 500 returned per run) are ingested in batch by `kc_db_ingest.py` into `iam_audit.access_events`; only `USER` and `REALM_ROLE_MAPPING` admin events (first 200 per run) are ingested, into `iam_audit.provisioning_log` | Self-signed cert means a first-connection MITM isn't cryptographically impossible without the client validating the CA out-of-band — same class of risk as any lab self-signed PKI (see Known Limitations) | 5-failure lockout, configured for 30 minutes, bounds brute-force, but is itself a potential DoS vector — an attacker who knows a real username can lock the legitimate user out by deliberately failing 5 logins | Realm-scoped RBAC (`finance-analyst`/`finance-admin`/`audit-viewer`) means a compromised low-privilege identity cannot self-escalate through the UI — escalation would require exploiting Keycloak itself, not this project's config |
| **Admin credentials (`KC_ADMIN_USER`/`PASSWORD`)** | N/A — this is the top-of-chain identity, not something else spoofs as | If leaked, an attacker can silently create/modify/delete any realm object, including disabling the audit ingestion itself | Admin API actions are logged by Keycloak's own admin event stream, ingested to `iam_audit.provisioning_log` — but a sufficiently privileged attacker could also purge or falsify this trail (**residual risk**, no independent write-once audit sink exists today) | `.env` holds these in plaintext; correctly gitignored (confirmed — never committed) and not readable by other local users given normal file permissions | N/A | Full admin credentials ARE the highest privilege tier in this system — there's no further elevation possible from here |
| **TOTP MFA (`CONFIGURE_TOTP`)** | TOTP shared secret, once enrolled, cannot be re-extracted through the UI — but TOTP itself is phishable via a real-time relay/proxy attack (acknowledged in README's Known Limitations as the reason FIDO2/WebAuthn is the production recommendation) | N/A | Enrollment and re-enrollment events are part of the Keycloak admin event stream | TOTP seed is stored server-side by Keycloak, not by this project's own code — this project's exposure is limited to enforcing the `CONFIGURE_TOTP` required action, not seed custody | N/A | N/A |
| **`iam_audit` PostgreSQL schema** | `PG_PASSWORD`-gated; only `kc_db_ingest.py` writes to it in the current design | An attacker with `PG_PASSWORD` (or root on the host) could edit `access_events`/`provisioning_log`/`session_snapshots` directly — **no tamper-evidence mechanism exists on this schema today** (unlike, e.g., pam-sim's `rotation.hash` pattern) — **flagged as a gap**, see §6 | Row-level `event_id`/timestamp data supports after-the-fact reconstruction, but only as strong as the schema's own tamper resistance above | Schema co-located on the same PostgreSQL instance as Keycloak's own realm data — a credential leak for one is not automatically a leak of the other (separate DB/schema), but they share a host-level trust boundary | N/A | N/A |
| **CSV audit artifacts (`data/reports/*.csv`)** | N/A | Files are plain CSV on local disk — trivially editable by anyone with filesystem access; not signed or checksummed | These are meant to be point-in-time evidence, not a live log — mutability here is a lower concern than for the DB tables above, but still worth noting | Contains real usernames and role/session metadata; correctly gitignored (`data/reports/` — confirmed in `.gitignore`) | N/A | N/A |
| **Python automation layer** | N/A — these scripts hold the admin/DB credentials, they're the trusted party | `kc_config.py`'s `get_admin_client()` factory is the single point all five scripts import from — a supply-chain-style compromise of this one file compromises every script that imports it | N/A | `.env` (containing `KC_ADMIN_PASSWORD`, `PG_PASSWORD`) is loaded via `python-dotenv`; correctly gitignored | N/A | Scripts run with the full capability of the admin/DB credentials they hold — no internal privilege separation between, e.g., the read-only `kc_audit.py` and the destructive `kc_deprovision.py` |

---

## 5. Attack scenario walkthroughs

**Scenario A — Attacker attempts credential stuffing against a known username.**
Five failed attempts trigger a lockout configured for 30 minutes. This is effective against stuffing but is itself a low-effort DoS against a specific known user (see STRIDE table above) — an attacker who wants to deny a specific admin or finance user access can do so with 5 deliberate failed logins. **Not currently mitigated**; production remediation would need a CAPTCHA or IP-based rate limit layered on top of the account-based lockout so the two failure modes aren't conflated.

**Scenario B — Attacker recovers a provisioned user's password but the account has since been deprovisioned.**
`kc_deprovision.py` revokes all active sessions at disable time, not just the account flag — so a recovered password for a disabled account yields no active session and a login attempt fails at Keycloak's own account-disabled check. **Mitigated** by the existing leaver workflow design.

**Scenario C — Attacker gains local unprivileged access to the RHEL 10 host.**
Cannot read `.env` (owned by the deploying user, standard file permissions — not group/world-readable per typical `git clone` + manual `.env` creation flow) or reach PostgreSQL directly (bound to the Podman-internal bridge, not the host's public interface). Would need privilege escalation to reach either. Same class of boundary as pam-sim's root-vs-unprivileged split.

**Scenario D — Attacker with `PG_PASSWORD` directly edits `iam_audit.provisioning_log` to remove evidence of an unauthorized role grant.**
**Not currently detectable** — this is the gap flagged in §4 and §6. Unlike pam-sim's `rotation.log` + `rotation.hash` tamper-evidence pattern, this project's audit schema has no independent integrity check today.

---

## 6. Residual risks / known gaps

1. **No tamper-evidence mechanism on the `iam_audit` schema.** An attacker (or a bug) that writes directly to PostgreSQL with valid `PG_PASSWORD` credentials can alter `access_events`/`provisioning_log`/`session_snapshots` without detection. This is a genuine gap surfaced by writing this document — not previously tracked in README's Known Limitations table. Recommended follow-up: either a periodic checksum-and-compare job (same pattern as pam-sim's `rotation.hash`) or PostgreSQL row-level `INSERT`-only permissions for the ingestion role with no `UPDATE`/`DELETE` grant.
2. **Account-lockout can be weaponized as a targeted DoS** against a known username (Scenario A) — no IP-based or CAPTCHA-based secondary control exists to distinguish "attacker guessing passwords" from "attacker deliberately locking out a legitimate user."
3. **Self-signed TLS** — already tracked in README's Known Limitations table (production path: PKI-issued cert via internal CA or Let's Encrypt).
4. **No privilege separation within the Python automation layer** — `kc_audit.py` (read-only reporting) and `kc_deprovision.py` (destructive account/session actions) both run with the same full admin credential today. A bug or injection in the lower-risk reporting script has the same blast radius as a bug in the destructive one.

---

## 7. Review cadence

This threat model should be re-reviewed whenever: a new OIDC/SAML client is registered in the `fintech-lab` realm, the trust boundary changes (e.g., Keycloak or PostgreSQL is ever exposed beyond the local Podman bridge), or a new automation script gains write access to the realm or the audit schema. No fixed calendar cadence is enforced in this lab; production deployments should tie this to the entity's periodic PCI DSS risk-analysis cycle (Req 12.3).
