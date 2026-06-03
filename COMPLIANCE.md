# Compliance Mapping — Keycloak IAM Lab
**Environment:** Keycloak 26.2.4 on RHEL 10 | Podman | PostgreSQL 16  
**Realm:** fintech-lab  
**Last Updated:** June 2026

---

## PCI DSS v4.0

| Requirement | Description | Implementation |
|---|---|---|
| 7.2.1 | Least privilege access control | Roles: `finance-analyst` (read), `finance-admin` (write), `audit-viewer` (read-only audit) |
| 7.2.2 | Privileged account controls | `finance-admin` flagged with `privileged_user=true` attribute |
| 7.3.1 | Access review | `kc_audit.py` generates quarterly access review CSV (`01_users_summary.csv`) |
| 8.2.1 | Unique user IDs | All users provisioned with unique username + `employee_id` attribute |
| 8.2.4 | Inactive accounts removed within 90 days | `kc_deprovision.py --audit-inactive --days 90` |
| 8.2.6 | Disable terminated user accounts immediately | `kc_deprovision.py --disable <username>` revokes sessions instantly |
| 8.2.8 | Session idle timeout ≤15 minutes | `ssoSessionIdleTimeout=1800s`, SQL Query 4 detects violations |
| 8.3.4 | Account lockout after failed attempts | Brute-force protection: 5 failures → 15 min lockout |
| 8.6.1 | MFA for all accounts | TOTP policy configured (SHA1, 6 digits, 30s) |
| 10.2.1 | Audit log — login events | `kc_audit.py` captures LOGIN, LOGIN_ERROR, LOGOUT events |
| 10.2.4 | Audit log — invalid access attempts | SQL Query 1: login failures last 24h |
| 10.2.5 | Audit log — privileged user actions | SQL Query 3: provisioning log, admin events CSV |
| 10.5.1 | Retain audit logs ≥12 months | `eventsExpiration=604800` (7 days active); extend via PostgreSQL archival |
| 10.6.1 | Protect audit logs from modification | Log permissions: `chmod 600`; PostgreSQL GRANT controls |
| 6.5.1 | TLS for all data in transit | Keycloak HTTPS on port 8443; self-signed CA; HTTP disabled |
| 1.3.1 | Restrict inbound traffic | `firewalld`: 8443 open; 5432/9000 localhost-only |

---

## SOX ITGC (IT General Controls)

| Control | Description | Implementation |
|---|---|---|
| CC6.1 | Logical access controls | Realm roles enforce least privilege; OIDC client scopes limit token claims |
| CC6.2 | New user provisioning | `kc_provision.py` Joiner workflow with mandatory role assignment and attribute tagging |
| CC6.3 | Access removal on termination | `kc_deprovision.py` Leaver workflow — disable + session revocation |
| CC6.6 | Restriction of privileged access | `finance-admin` isolated role; `privileged_user` attribute tracked in audit |
| CC7.1 | System monitoring | Admin events enabled; `adminEventsDetailsEnabled=true` |
| CC7.2 | Anomaly review | `kc_audit.py` generates login event and admin event reports |
| CC7.3 | Incident response | Brute-force lockout automated; audit trail preserved in PostgreSQL |

---

## ISO 27001:2022

| Control | Description | Implementation |
|---|---|---|
| A.5.15 | Access control policy | Realm-level RBAC enforced via Keycloak roles |
| A.5.16 | Identity management | Unique user provisioning with `employee_id`, `department`, `cost_center` attributes |
| A.5.17 | Authentication information | Passwords set programmatically; TOTP enforced via authentication flow |
| A.5.18 | Access rights | Role assignments logged in `iam_audit.provisioning_log` |
| A.5.33 | Protection of records | Audit logs protected via file permissions and PostgreSQL access controls |
| A.8.2 | Privileged access rights | `finance-admin` flagged; tracked separately in audit queries |
| A.8.15 | Logging | Events enabled for fintech-lab realm; 7-day retention active |
| A.8.16 | Monitoring activities | `kc_audit.py` session snapshots and event collection |

---

## NIST 800-53 Rev 5

| Control | Family | Description | Implementation |
|---|---|---|---|
| AC-2 | Access Control | Account management | `kc_provision.py` Joiner + `kc_deprovision.py` Leaver workflows |
| AC-2(j) | Access Control | Account termination | `kc_deprovision.py --remove` deletes account and revokes all sessions |
| AC-3 | Access Control | Access enforcement | RBAC via Keycloak realm roles + client scopes |
| AC-7 | Access Control | Unsuccessful login attempts | Brute-force: 5 attempts → lockout |
| AC-11 | Access Control | Session lock | `ssoSessionIdleTimeout=1800s` |
| AC-17 | Access Control | Remote access | OIDC/SAML token-based authentication for remote clients |
| AU-2 | Audit & Accountability | Event logging | Login, logout, error, admin events captured |
| AU-3 | Audit & Accountability | Content of audit records | Events include: time, type, user, IP, client, error detail |
| AU-9 | Audit & Accountability | Protection of audit information | `chmod 600` logs; PostgreSQL GRANT-controlled schema |
| AU-12 | Audit & Accountability | Audit record generation | Keycloak event listeners + PostgreSQL `iam_audit` schema |
| IA-2 | Identification & Auth | User identification | Unique usernames enforced; `employee_id` attribute required |
| IA-5 | Identification & Auth | Authenticator management | Passwords set programmatically; TOTP second factor |
| SC-8 | System & Communications | Transmission confidentiality | TLS 1.2+ enforced; HTTP disabled |
| SC-28 | System & Communications | Protection at rest | PostgreSQL volume persistence; container isolation via Podman |
| SI-2 | System & Info Integrity | Flaw remediation | Keycloak 26.2.4 (latest); RHEL 10 subscription-managed updates |

---

## CIS RHEL 10 Benchmarks

| Benchmark | Description | Implementation |
|---|---|---|
| 3.2.1 | Disable source routing | `net.ipv4.conf.all.accept_source_route=0` via sysctl |
| 3.2.2 | Disable ICMP redirects | `net.ipv4.conf.all.accept_redirects=0` via sysctl |
| 3.2.4 | Log suspicious packets | `net.ipv4.conf.all.log_martians=1` via sysctl |
| 3.3.1 | Enable TCP SYN cookies | `net.ipv4.tcp_syncookies=1` via sysctl |
| 4.1.1 | Firewall active | `firewalld` enabled and running |
| 4.1.2 | Default deny inbound | Only port 8443 open externally |

---

## Audit Artifacts

| Artifact | Location | Purpose |
|---|---|---|
| User summary | `data/reports/01_users_summary.csv` | Access review evidence |
| Active sessions | `data/reports/02_active_sessions.csv` | Session monitoring |
| Login events | `data/reports/03_login_events.csv` | Authentication audit trail |
| Admin events | `data/reports/04_admin_events.csv` | Privileged action audit trail |
| Realm export | `config/fintech-lab-export.json` | Configuration baseline |
| Hardening log | `logs/hardening.log` | Security configuration evidence |
| SQL queries | `sql/kc_audit_queries.sql` | 7 compliance query templates |