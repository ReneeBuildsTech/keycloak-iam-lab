# Keycloak IAM Lab — Enterprise Identity & Access Management

![RHEL 10](https://img.shields.io/badge/RHEL-10-EE0000?style=flat&logo=redhat)
![Keycloak](https://img.shields.io/badge/Keycloak-26.2.4-4D4D4D?style=flat)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791?style=flat&logo=postgresql)
![Podman](https://img.shields.io/badge/Podman-5.8.2-892CA0?style=flat)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python)
![License](https://img.shields.io/badge/License-MIT-green?style=flat)

A production-grade Identity and Access Management lab built on RHEL 10, demonstrating enterprise IAM architecture, Python automation, compliance controls, and security hardening across PCI DSS v4.0, SOX ITGC, ISO 27001, NIST 800-53, and CIS RHEL 10 benchmarks.

---

## Architecture Overview

┌─────────────────────────────────────────────────────┐
│                   RHEL 10 Host (Hyper-V)            │
│                                                     │
│  ┌─────────────────┐     ┌─────────────────────┐   │
│  │   Keycloak      │     │    PostgreSQL 16     │   │
│  │   26.2.4        │────▶│    keycloak DB       │   │
│  │   HTTPS :8443   │     │    iam_audit schema  │   │
│  │   Health :9000  │     │    :5432             │   │
│  └────────┬────────┘     └─────────────────────┘   │
│           │         keycloak-net (Podman bridge)    │
│  ┌────────▼────────────────────────────────────┐   │
│  │           Python Automation Layer           │   │
│  │  kc_provision  kc_audit  kc_deprovision     │   │
│  │  kc_db_ingest  kc_config                    │   │
│  └─────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────┘

---

## Tech Stack

| Component | Technology | Version |
|---|---|---|
| OS | Red Hat Enterprise Linux | 10 |
| IAM Platform | Keycloak | 26.2.4 |
| Database | PostgreSQL | 16 |
| Container Runtime | Podman | 5.8.2 |
| Automation | Python | 3.12 |
| IAM Client | python-keycloak | 7.1.1 |
| TLS | OpenSSL | 3.5.5 |
| Version Control | Git | 2.52.0 |

---

## Features

### Identity & Access Management
- **fintech-lab realm** — isolated tenant with enterprise security policies
- **OIDC client** (`oidc-web-app`) — confidential client with PKCE, JWT role claims
- **SAML 2.0 client** (`saml-sp`) — SP-initiated SSO
- **RBAC** — `finance-analyst`, `finance-admin`, `audit-viewer` roles
- **MFA** — TOTP policy (SHA1, 6-digit, 30s)
- **Brute-force protection** — 5 failures → 15 min lockout

### Python Automation (JML Lifecycle)
- `kc_provision.py` — Joiner workflow: realm config, user creation, role assignment
- `kc_audit.py` — Token + session audit, generates 4 compliance CSV reports
- `kc_deprovision.py` — Leaver workflow: disable, session revocation, inactive user audit
- `kc_db_ingest.py` — Ingests Keycloak events into PostgreSQL audit schema

### Security Hardening
- TLS enforced on all endpoints (HTTP disabled)
- Self-signed CA + server cert with SAN
- `firewalld` rules — only port 8443 externally accessible
- CIS RHEL 10 kernel hardening via `sysctl`
- Non-privileged Podman containers

### Audit & Compliance
- `iam_audit` PostgreSQL schema — 3 tables, indexed for performance
- 7 SQL compliance queries covering PCI DSS, SOX, ISO 27001
- Real-time event ingestion from Keycloak Admin API
- CSV audit reports for access reviews and incident response

---

## Project Structure

keycloak-iam-lab/
├── .env                        # Environment variables (not committed)
├── .gitignore
├── COMPLIANCE.md               # 51 controls across 5 frameworks
├── SECURITY_PLUS.md            # CompTIA Security+ SY0-701 mapping
├── README.md
├── certs/
│   ├── ca.crt                  # Self-signed CA certificate
│   └── keycloak.crt            # Server TLS certificate
├── config/
│   └── fintech-lab-export.json # Realm configuration export
├── data/
│   ├── pgdata/                 # PostgreSQL volume (not committed)
│   └── reports/                # Audit CSV reports (not committed)
├── docs/
├── logs/                       # Runtime logs (not committed)
├── scripts/
│   ├── kc_config.py            # Shared config + admin client factory
│   ├── kc_provision.py         # Joiner workflow
│   ├── kc_audit.py             # Audit report generation
│   ├── kc_deprovision.py       # Leaver workflow
│   ├── kc_db_ingest.py         # PostgreSQL audit ingest
│   └── harden_keycloak.sh      # CIS RHEL 10 hardening script
└── sql/
└── kc_audit_queries.sql    # 7 compliance audit queries

---

## Quick Start

### Prerequisites
- RHEL 10 (or compatible) with active subscription
- Podman 5.x
- Python 3.12+
- OpenSSL 3.x

### 1. Clone the repository
```bash
git clone https://github.com/ReneeBea/keycloak-iam-lab.git
cd keycloak-iam-lab
```

### 2. Configure environment
```bash
cp .env.example .env
# Edit .env with your credentials
chmod 600 .env
```

### 3. Generate TLS certificates
```bash
cd certs
openssl genrsa -out ca.key 4096
openssl req -new -x509 -days 1825 -key ca.key -out ca.crt \
  -subj "/C=US/ST=Texas/L=Austin/O=FintechLab/OU=Security/CN=FintechLab-CA"
openssl genrsa -out keycloak.key 2048
openssl req -new -key keycloak.key -out keycloak.csr \
  -subj "/C=US/ST=Texas/L=Austin/O=FintechLab/OU=IAM/CN=localhost"
cat > san.ext << 'EOF'
[SAN]
subjectAltName=DNS:localhost,DNS:keycloak,IP:127.0.0.1
EOF
openssl x509 -req -days 365 -in keycloak.csr \
  -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out keycloak.crt -extfile san.ext -extensions SAN
```

### 4. Start the stack
```bash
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
```

### 5. Install Python dependencies
```bash
pip3 install python-keycloak requests python-dotenv psycopg2-binary --user
```

### 6. Run provisioning
```bash
python3 scripts/kc_provision.py
```

### 7. Access admin console
---

## Usage

### Run audit report
```bash
python3 scripts/kc_audit.py
# Generates CSV reports in data/reports/
```

### Ingest events to PostgreSQL
```bash
python3 scripts/kc_db_ingest.py
```

### Disable a user (Leaver workflow)
```bash
python3 scripts/kc_deprovision.py --disable <username>
```

### Check inactive users
```bash
python3 scripts/kc_deprovision.py --audit-inactive --days 90
```

### Run hardening script
```bash
bash scripts/harden_keycloak.sh
```

---

## Compliance Coverage

| Framework | Controls Mapped |
|---|---|
| PCI DSS v4.0 | 16 |
| SOX ITGC | 7 |
| ISO 27001:2022 | 8 |
| NIST 800-53 Rev 5 | 14 |
| CIS RHEL 10 | 6 |
| **Total** | **51** |

See [COMPLIANCE.md](COMPLIANCE.md) for full control mapping.

---

## Security+ SY0-701 Coverage

All 5 exam domains demonstrated with hands-on evidence.  
See [SECURITY_PLUS.md](SECURITY_PLUS.md) for domain mapping.

---

## Security Notes

- Certificates in this repo are self-signed and for lab use only
- Private keys are excluded via `.gitignore` — never committed
- `.env` credentials are excluded — use `.env.example` as template
- `start-dev` mode replaced with production `start` command
- All containers run non-privileged

---

## Author

**Renee** — IAM Engineer | Security+ | RHCSA (in progress)  
GitHub: [@ReneeBea](https://github.com/ReneeBea)

---

## License

MIT License — see [LICENSE](LICENSE) for details.