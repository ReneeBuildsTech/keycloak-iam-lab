# Keycloak IAM Lab - Final Session Log v4
Dates: June 2-3, 2026
Environment: RHEL 10 on Hyper-V | Keycloak 26.2.4 | PostgreSQL 16 | Podman
Project Path: ~/projects/keycloak-iam-lab
VS Code Remote SSH: $USER@<internal-host-ip>

## Session Summary

Starting from a broken VirtualBox hypervisor conflict and no clipboard support, this session built a fully functional enterprise-grade IAM portfolio project from scratch on RHEL 10 running under Hyper-V. The final deliverable is a GitHub-ready repository with 6 clean commits covering a full Keycloak IAM stack, Python JML automation, PostgreSQL audit pipeline, TLS hardening, and documentation mapped to 5 compliance frameworks and CompTIA Security+ SY0-701.

## Issue 1 - Bi-Directional Clipboard

Problem: Hyper-V does not support clipboard natively. XRDP unavailable on RHEL 10 EPEL.

Resolution: VS Code Remote SSH
  Set-VMhost -EnableEnhancedSessionMode $true
  Set-VM -VMName "rhel10-iam" -EnhancedSessionTransportType HvSocket
  Installed VS Code + Remote SSH extension
  Connected: $USER@<internal-host-ip>
  IMPORTANT: Always use the remote bash terminal in VS Code, not PowerShell.

## Phase 1: Dependencies

  sudo dnf update -y
  sudo dnf install -y python3 python3-pip openssl jq curl git postgresql
  pip3 install python-keycloak requests python-dotenv psycopg2-binary --user
  systemctl --user enable --now podman.socket

Versions: Python 3.12.13, OpenSSL 3.5.5, Git 2.52.0, podman 5.8.2, python-keycloak 7.1.1

## Phase 2: TLS Certificates + Container Deployment

Certs:
  CA: RSA-4096, self-signed, 5yr
  Server: RSA-2048, SAN (localhost, keycloak, 127.0.0.1), 1yr valid

Containers:
  podman network create keycloak-net
  podman run -d --name kc-postgres ... docker.io/postgres:16
  podman run -d --name keycloak ... quay.io/keycloak/keycloak:26.2.4 start
  Health: UP -- https://localhost:8443

Auto-start:
  podman generate systemd --name keycloak --files --new
  podman generate systemd --name kc-postgres --files --new
  systemctl --user enable container-keycloak.service container-kc-postgres.service

## Phase 3: Realm, OIDC, SAML Configuration

fintech-lab Realm:
  Brute-force: 5 failures, 15 min lockout
  Events + admin events: 7 day retention

Clients:
  oidc-web-app: OpenID Connect (confidential, PKCE)
  https://localhost:3001/saml: SAML 2.0

Roles + Users:
  finance-analyst  | alice.finance | REDACTED_PASSWORD
  finance-admin    | bob.admin     | REDACTED_PASSWORD
  audit-viewer     | carol.audit   | REDACTED_PASSWORD

## Phase 4: Python Automation Scripts

python-keycloak 7.x Critical Fix:
  Always separate auth realm from target realm:
  KeycloakOpenIDConnection(
      realm_name=target_realm,
      user_realm_name="master",
      ...
  )

Additional 7.x fixes:
  get_clients() - no query param, filter client-side
  get_events(max=N) - no type param, filter in Python

Scripts:
  kc_config.py       - Shared config + admin client factory
  kc_provision.py    - Joiner workflow
  kc_audit.py        - Session + event audit, 4 CSV reports
  kc_deprovision.py  - Leaver workflow
  kc_db_ingest.py    - PostgreSQL audit ingest pipeline

## Phase 5: PostgreSQL Audit Schema

  CREATE SCHEMA iam_audit;
  CREATE TABLE iam_audit.access_events      -- login/logout events
  CREATE TABLE iam_audit.provisioning_log   -- JML audit trail
  CREATE TABLE iam_audit.session_snapshots  -- session snapshots

Live finding: 12 LOGIN_ERROR events for admin from 10.89.0.3 over 31 minutes
PCI DSS 8.3.4 brute-force finding confirmed.

## Phase 6: SQL Audit Queries (sql/kc_audit_queries.sql)

7 queries:
  1. Login failures last 24h         - PCI DSS 10.2.4
  2. Brute force candidates >5/hr    - PCI DSS 8.3.4
  3. Privileged account activity     - SOX / PCI 10.2.5
  4. Idle session violations         - PCI DSS 8.2.8
  5. SoD violations                  - SOX CC6.1
  6. Quarterly access review         - SOX CC6.2
  7. Daily auth summary 7 days       - PCI DSS 10.6

## Phase 7: Hardening Script (scripts/harden_keycloak.sh)

All checks passed:
  firewalld: 8443 open, 5432/9000 localhost-only
  sysctl: source routing, redirects, SYN cookies, martians
  TLS cert valid 364 days
  Keycloak HTTPS: HTTP 200
  Container privileged: false

Note: Write scripts via Python when VS Code heredoc issues occur.

## Phase 8: COMPLIANCE.md

52 controls:
  PCI DSS v4.0    - 16 controls
  SOX ITGC        - 7 controls
  ISO 27001:2022  - 8 controls
  NIST 800-53 R5  - 15 controls
  CIS RHEL 10     - 6 controls

## Phase 9: SECURITY_PLUS.md (SY0-701)

All 5 domains mapped to lab components:
  1.0 General Security Concepts         12%  - Covered
  2.0 Threats, Vulnerabilities          22%  - Covered
  3.0 Security Architecture             18%  - Covered
  4.0 Security Operations               28%  - Covered
  5.0 Program Management and Oversight  20%  - Covered

## Phase 10: README.md

Full GitHub landing page:
  Architecture diagram (ASCII), tech stack, features, project structure,
  quick start guide, usage examples, compliance summary, security notes.

## Phase 11: .env.example

Safe credential template committed to Git. .env excluded via .gitignore.

## Optional Portfolio Tasks (All Completed)

  kc_deprovision.py --disable alice.finance  - Disabled + sessions revoked
  PostgreSQL audit ingest                    - 12 login + 12 provisioning events
  OIDC token acquisition + JWT decode        - finance-admin role in claims confirmed

JWT claims for bob.admin:
  preferred_username: bob.admin
  realm_roles: [finance-admin, default-roles-fintech-lab, ...]
  email: bob@fintech-lab.local

## Git Repository

Identity:
  git config --global user.name "ReneeBea"
  git config --global user.email "231938589+ReneeBea@users.noreply.github.com"
  After username change: 231938589+newname@users.noreply.github.com

Commit History:
  a130d7a - docs: add .env.example template
  cbccc6f - docs: add README
  1b3a785 - docs: Security+ SY0-701 domain mapping
  14829bf - feat: PostgreSQL audit ingest pipeline
  eff5cde - docs: COMPLIANCE.md
  92fa901 - initial scaffold

.gitignore excludes:
  .env, certs/*.key, certs/*.csr, certs/*.srl
  scripts/__pycache__, *.pyc
  logs/, data/pgdata/, data/reports/

## Full Verification Checklist (All Passed)

  Containers up        - Both up 28+ hours
  Keycloak health      - UP
  fintech-lab realm    - Issuer confirmed
  PostgreSQL           - Accepting connections
  iam_audit tables     - 12 rows each
  Git log              - 6 clean commits

## Quick Reference

  Keycloak Admin URL  : https://localhost:8443/admin/master/console/#/fintech-lab
  Admin Username      : admin
  Admin Password      : REDACTED_ADMIN_PASSWORD
  OIDC Client Secret  : REDACTED_CLIENT_SECRET
  SSH                 : $USER@<internal-host-ip>
  Project Path        : ~/projects/keycloak-iam-lab
  Keycloak Image      : quay.io/keycloak/keycloak:26.2.4
  PostgreSQL Image    : docker.io/postgres:16
  Podman Network      : keycloak-net

## Project 1 - Final Completion Status

  Keycloak 26.2.4 + TLS              - Complete
  PostgreSQL 16 + iam_audit schema   - Complete
  fintech-lab realm + OIDC/SAML      - Complete
  Python automation (JML lifecycle)  - Complete
  PostgreSQL audit ingest pipeline   - Complete
  JWT token with role claims         - Complete
  7 SQL compliance queries           - Complete
  Hardening script (CIS RHEL 10)     - Complete
  COMPLIANCE.md (52 controls)        - Complete
  SECURITY_PLUS.md (SY0-701)         - Complete
  README.md (GitHub landing page)    - Complete
  .env.example (safe template)       - Complete
  Git initialized + 6 commits        - Complete
  GitHub push                        - End of week

## Remaining Tasks (Next Session)

  Update GitHub username      - Workshopping new handle + domain
  Update git noreply email    - 231938589+newname@users.noreply.github.com
  Fix root commit message     - git config --global core.editor "nano" then git rebase -i --root
  Create GitHub repo          - Public portfolio repo
  Push 6 commits              - SSH key or PAT authentication
  bcdedit dual-boot profiles  - VirtualBox mode for academic courses
  Project 2                   - Next portfolio piece

## Known Issues + Workarounds

  VS Code saves locally instead of remote  - Always verify remote bash terminal, not PowerShell
  VS Code file saves to wrong directory    - Right-click correct folder in sidebar before creating
  Bash heredoc hangs in terminal           - Write scripts via Python instead
  vim editor in git rebase                 - git config --global core.editor "nano"
  XRDP unavailable on RHEL 10             - Use VS Code Remote SSH for clipboard
