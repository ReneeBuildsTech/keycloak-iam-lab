# CompTIA Security+ (SY0-701) Mapping
**Project:** Keycloak IAM Lab — RHEL 10 | Keycloak 26.2.4 | PostgreSQL 16  
**Exam Version:** SY0-701  
**Purpose:** Maps hands-on lab components to Security+ exam objectives as portfolio evidence.

---

## Domain 1.0 — General Security Concepts

| Objective | Topic | Lab Evidence |
|---|---|---|
| 1.1 | Security controls | Brute-force lockout (configured: 5 failures, 30 minutes), TOTP MFA, session timeouts, firewalld rules |
| 1.2 | Threat intelligence | Login failure patterns captured in `iam_audit.access_events` |
| 1.3 | Cryptography | TLS 1.2+ enforced; RSA-2048 server cert; RS256 JWT signing |
| 1.4 | Authentication | OIDC password + MFA flow; SAML SP configuration |
| 1.5 | Authorization | RBAC via realm roles; least privilege enforced per PCI DSS Req 7.2 |

---

## Domain 2.0 — Threats, Vulnerabilities & Mitigations

| Objective | Topic | Lab Evidence |
|---|---|---|
| 2.1 | Threat actors | Simulated brute-force: 12 LOGIN_ERROR events from 10.89.0.3 |
| 2.2 | Vulnerability types | Credential stuffing mitigated via brute-force protection |
| 2.3 | Social engineering | MFA (TOTP) enforced to mitigate phishing credential theft |
| 2.4 | Malware | Container isolation via Podman (daemonless, rootless-capable) |
| 2.5 | Application attacks | PKCE enforced on OIDC client (`pkce.code.challenge.method=S256`) |
| 2.6 | Cryptographic attacks | RS256 JWT signing; TLS self-signed CA; cert expiry monitoring |

---

## Domain 3.0 — Security Architecture

| Objective | Topic | Lab Evidence |
|---|---|---|
| 3.1 | Security models | Zero-trust: every request requires valid JWT; no implicit trust |
| 3.2 | Enterprise infrastructure | Containerized IAM stack on RHEL 10; Podman network isolation |
| 3.3 | Network architecture | `keycloak-net` isolated Podman bridge; per the README run commands 5432, 8443 and 9000 are published on `127.0.0.1` only. The firewall script leaves other firewall rules untouched, and the host firewall reflects other lab projects |
| 3.4 | Cloud & virtualization | Hyper-V Type-1 hypervisor; container runtime security |
| 3.5 | Identity federation | OIDC (`oidc-web-app`) + SAML (`saml-sp`) clients configured |
| 3.6 | Cryptography in architecture | TLS termination at Keycloak; PostgreSQL volume persistence |

---

## Domain 4.0 — Security Operations

| Objective | Topic | Lab Evidence |
|---|---|---|
| 4.1 | Common security techniques | Hardening script: sysctl, firewalld, TLS validation |
| 4.2 | Vulnerability scanning | CIS RHEL 10 benchmark applied via `harden_keycloak.sh` |
| 4.3 | Alert tuning | SQL Query 2: brute-force candidates flagged at 5 or more failures/hr |
| 4.4 | Identity management | JML lifecycle: `kc_provision.py` (Joiner) + `kc_deprovision.py` (Leaver) |
| 4.5 | Alerting & monitoring | `kc_audit.py` generates login, session, and admin event reports |
| 4.6 | Incident response | Session revocation on disable: `admin.user_logout()` called immediately |
| 4.7 | Digital forensics | `iam_audit.access_events` preserves IP, timestamp, event type, outcome |
| 4.8 | Data sources for investigations | 4 CSV audit reports + PostgreSQL audit schema |

---

## Domain 5.0 — Security Program Management & Oversight

| Objective | Topic | Lab Evidence |
|---|---|---|
| 5.1 | Elements of effective security | COMPLIANCE.md maps 52 controls across 5 frameworks |
| 5.2 | Regulations & standards | PCI DSS v4.0, SOC 2, ISO 27001, NIST 800-53, CIS RHEL 10 |
| 5.3 | Audits & assessments | Quarterly access review report (SQL Query 6) |
| 5.4 | Privacy concepts | PII handling: user attributes scoped to `pci_scope` flag |
| 5.5 | Risk management | Brute-force policy, session idle timeout, cert expiry monitoring |
| 5.6 | Data classifications | `pci_scope=true` attribute tags users in regulated scope |

---

## Key Security Concepts Demonstrated

### Authentication Protocols
- **OIDC (OpenID Connect):** Token-based auth with JWT; RS256 signed; PKCE enforced
- **SAML 2.0:** SP-initiated SSO; assertion signing configured
- **TOTP MFA:** RFC 6238 compliant; SHA1/6-digit/30s

### Cryptography
- **Asymmetric:** RSA-4096 CA key; RSA-2048 server cert; RS256 JWT
- **TLS:** HTTPS enforced on 8443; plain HTTP disabled on the main listener (`KC_HTTP_ENABLED=false`); SAN cert with localhost + IP
- **Hashing:** TOTP uses HmacSHA1; Keycloak password hashing via bcrypt

### Access Control Models
- **RBAC:** `finance-analyst`, `finance-admin`, `audit-viewer` roles
- **Least Privilege:** Role scoping per PCI DSS Req 7.2
- **Separation of Duties:** SQL Query 5 is written to detect analyst + admin SoD violations, but it cannot match role names with the current ingestion mapping (README Known Limitations)

### Monitoring & Logging
- **SIEM-ready:** `iam_audit` PostgreSQL schema consumable by Splunk/ELK
- **Event types captured:** LOGIN, LOGIN_ERROR, LOGOUT, admin events
- **Retention:** 7-day Keycloak event expiration; events are copied to PostgreSQL in batch; no archival job in this repo

### Incident Response
- **Detection:** Brute-force candidates reported by SQL Query 2 (on-demand query; no alerting)
- **Containment:** `kc_deprovision.py --disable` disables the account and revokes its sessions when run manually; an account that is already disabled returns before session revocation
- **Evidence preservation:** Events copied to PostgreSQL in batch; no tamper-evidence mechanism (see THREAT_MODEL.md §6)

---

## Exam Objective Cross-Reference (SY0-701)

| Exam Section | Percentage | Lab Coverage |
|---|---|---|
| 1.0 General Security Concepts | 12% | ✅ Cryptography, authentication, authorization |
| 2.0 Threats, Vulnerabilities & Mitigations | 22% | ✅ Brute-force, PKCE, container isolation |
| 3.0 Security Architecture | 18% | ✅ Zero-trust, network isolation, federation |
| 4.0 Security Operations | 28% | ✅ JML, monitoring, IR, forensics |
| 5.0 Program Management & Oversight | 20% | ✅ Compliance frameworks, risk, audit |

**Overall lab coverage: all 5 domains represented with hands-on evidence.**