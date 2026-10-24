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
| 7.2.4 | Access review | `kc_audit.py` generates the user summary CSV used for access review, on demand (`01_users_summary.csv`) |
| 8.2.1 | Unique user IDs | All users provisioned with unique username + `employee_id` attribute |
| 8.2.5 | Access for terminated users immediately revoked | `kc_deprovision.py --disable` disables the account and revokes its active sessions in the same run; it is run manually per termination; an account that is already disabled returns before session revocation |
| 8.2.6 | Inactive accounts removed or disabled within 90 days | `kc_deprovision.py --audit-inactive --days 90` reports accounts whose newest live-session `lastAccess` (or `createdTimestamp`) is older than 90 days; it does not disable or remove them (`--disable` is a separate step) |
| 8.2.8 | Re-authentication after 15 minutes idle | Gap: realm `ssoSessionIdleTimeout` is 1800 seconds (30 minutes), above the 15-minute figure; `oidc-web-app` sets `client.session.idle.timeout` to 900 seconds (not tested live). SQL Query 4 flags stored session snapshots whose last access is more than 15 minutes old |
| 8.3.4 | Account lockout after failed attempts | Brute-force protection: 5 failures → lockout configured for 30 minutes (`failureFactor` 5; `waitIncrementSeconds` and `maxFailureWaitSeconds` 1800). Per Keycloak's documented brute-force logic, failures less than `quickLoginCheckMilliSeconds` (1000 ms) apart before the fifth failure can lock the account for `minimumQuickLoginWaitSeconds` (60 s); that path was not tested live |
| 8.4.2 | MFA for all access into the CDE | `CONFIGURE_TOTP` required action at user creation and OTP step required in the browser flow; TOTP policy SHA1, 6 digits, 30s. Not applied to the master-realm admin used by the scripts or to direct access grants |
| 10.2.1 | Audit log — login events | `kc_audit.py` captures LOGIN, LOGIN_ERROR, LOGOUT events |
| 10.2.1.4 | Audit log — invalid access attempts | SQL Query 1: login failures last 24h |
| 10.2.1.5 | Audit log: changes to identification and authentication credentials (account creation, privilege elevation) | SQL Query 3: provisioning log, admin events CSV |
| 10.5.1 | Audit log retention: 12 months, 3 months immediately available | Gap: Keycloak `eventsExpiration` and `adminEventsExpiration` are 604800 seconds (7 days). `kc_db_ingest.py` copies events into `iam_audit` in batch (first 500 login events and first 200 admin events per run); the repo has no archival or retention job |
| 10.3 | Protection of audit logs | `chmod 600` on `logs/hardening.log` (`harden_keycloak.sh:66`); access to `iam_audit` depends on PostgreSQL credentials (no GRANT statements in `sql/kc_audit_schema.sql`); no tamper-evidence mechanism (see THREAT_MODEL.md) |
| 4.2.1 | Strong cryptography for PAN over open, public networks (analogue only: the lab holds no PAN) | Keycloak HTTPS on port 8443 with a self-signed CA, not a publicly trusted CA; `KC_HTTP_ENABLED=false` for the main listener |
| 1.3.1 | Restrict inbound traffic | Per the README run commands, 8443, 9000 and 5432 are published on `127.0.0.1` only. `harden_keycloak.sh` enables firewalld, removes the `http` service and adds 8443/tcp; it leaves other firewall rules untouched, and the host firewall reflects other lab projects |

---

## SOC 2 Trust Services Criteria

| Control | Description | Implementation |
|---|---|---|
| CC6.1 | Logical access security | Realm roles enforce least privilege; OIDC client scopes limit token claims |
| CC6.2 | Registration and authorization of new users | `kc_provision.py` Joiner workflow with role assignment and attribute tagging; the script has no approval step |
| CC6.3 | Access removal on termination | `kc_deprovision.py` Leaver workflow — disable + session revocation |
| CC6.1 | Restriction of privileged access | `finance-admin` isolated role; `privileged_user` attribute tracked in audit |
| CC7.1 | Detection of configuration changes | Admin events enabled (`adminEventsEnabled`, `adminEventsDetailsEnabled`) record realm changes; ingestion is batch and there is no alerting |
| CC7.2 | Monitoring for anomalies and security events | `kc_audit.py` generates on-demand login event and admin event reports; no alerting |
| CC7.3 | Evaluation of security events | SQL Query 2 reports repeated login failures for manual evaluation; brute-force lockout is configured (5 failures, 30 minutes); events are stored in PostgreSQL by batch ingestion |

---

## ISO 27001:2022

| Control | Description | Implementation |
|---|---|---|
| A.5.15 | Access control policy | Realm-level RBAC enforced via Keycloak roles |
| A.5.16 | Identity management | Unique user provisioning with `employee_id`, `department`, `cost_center` attributes |
| A.5.17 | Authentication information | Passwords set programmatically; TOTP enforced via authentication flow |
| A.5.18 | Access rights | Role assignments logged in `iam_audit.provisioning_log` |
| A.5.33 | Protection of records | `chmod 600` on `logs/hardening.log` (`harden_keycloak.sh:66`); access to `iam_audit` depends on PostgreSQL credentials (no GRANT statements in `sql/kc_audit_schema.sql`); no tamper-evidence mechanism (see THREAT_MODEL.md) |
| A.8.2 | Privileged access rights | `finance-admin` flagged; tracked separately in audit queries |
| A.8.15 | Logging | Events enabled for fintech-lab realm; 7-day retention active |
| A.8.16 | Monitoring activities | `kc_audit.py` session snapshots and event collection |

---

## NIST 800-53 Rev 5

| Control | Family | Description | Implementation |
|---|---|---|---|
| AC-2 | Access Control | Account management | `kc_provision.py` Joiner + `kc_deprovision.py` Leaver workflows |
| AC-2 | Access Control | Account termination | `kc_deprovision.py --remove` deletes account and revokes all sessions |
| AC-3 | Access Control | Access enforcement | RBAC via Keycloak realm roles + client scopes |
| AC-7 | Access Control | Unsuccessful login attempts | Brute-force: 5 failures → lockout configured for 30 minutes |
| AC-11 | Access Control | Session lock | `ssoSessionIdleTimeout=1800s` |
| AC-17 | Access Control | Remote access | OIDC/SAML token-based authentication for remote clients |
| AU-2 | Audit & Accountability | Event logging | Login, logout, error, admin events captured |
| AU-3 | Audit & Accountability | Content of audit records | Events include: time, type, user, IP, client, error detail |
| AU-9 | Audit & Accountability | Protection of audit information | `chmod 600` on `logs/hardening.log` (`harden_keycloak.sh:66`); access to `iam_audit` depends on PostgreSQL credentials (no GRANT statements in `sql/kc_audit_schema.sql`) |
| AU-12 | Audit & Accountability | Audit record generation | Keycloak event listeners + PostgreSQL `iam_audit` schema |
| IA-2 | Identification & Auth | User identification | Unique usernames enforced; `employee_id` attribute required |
| IA-5 | Identification & Auth | Authenticator management | Passwords set programmatically; TOTP second factor |
| SC-8 | System & Communications | Transmission confidentiality | TLS 1.2+ enforced; plain HTTP disabled on the main listener (`KC_HTTP_ENABLED=false`) |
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
| 4.1.2 | Default deny inbound | `harden_keycloak.sh` adds 8443/tcp and removes the `http` service in firewalld and sets no other firewall rule; the README run commands publish the three ports on `127.0.0.1`. The script leaves other firewall rules untouched, and the host firewall reflects other lab projects |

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