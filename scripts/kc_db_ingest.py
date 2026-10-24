#!/usr/bin/env python3
"""
kc_db_ingest.py
---------------
Pulls events from Keycloak Admin API and writes them
into the iam_audit PostgreSQL schema.

Compliance mapping:
  PCI DSS v4.0 Req 10.2   Audit log ingestion
  PCI DSS v4.0 Req 10.5.1 Audit log retention (copies events to PostgreSQL; no retention job)
  SOC 2 CC7.2              Monitoring for anomalies and security events (batch ingestion; no alerting)
  NIST 800-53 AU-12        Audit record generation
"""
import os
import sys
from pathlib import Path
import psycopg2
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(__file__))
from kc_config import get_admin_client, KC_REALM
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

DB_CONFIG = {
    "host": os.getenv("PG_HOST", "localhost"),
    "port": int(os.getenv("PG_PORT", "5432")),
    "dbname": os.getenv("PG_DB", "keycloak"),
    "user": os.getenv("PG_USER", "keycloak"),
    "password": os.getenv("PG_PASSWORD"),
}

def get_db_connection():
    return psycopg2.connect(**DB_CONFIG)

def ingest_login_events(admin, conn):
    print("\n[*] Ingesting login events...")
    events = admin.get_events(query={"max": 500})
    login_events = [
        e for e in events
        if e.get("type") in ("LOGIN", "LOGIN_ERROR", "LOGOUT")
    ]
    cur = conn.cursor()
    inserted = 0
    for e in login_events:
        cur.execute("""
            INSERT INTO iam_audit.access_events
                (event_time, event_type, username, realm, client_id,
                 ip_address, outcome, error_detail, pci_scope)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
        """, (
            datetime.fromtimestamp(e.get("time", 0) / 1000, tz=timezone.utc),
            e.get("type"),
            e.get("details", {}).get("username") or e.get("userId"),
            KC_REALM,
            e.get("clientId"),
            e.get("ipAddress"),
            "SUCCESS" if e.get("type") == "LOGIN" else "FAILURE",
            e.get("error"),
            True,
        ))
        inserted += 1
    conn.commit()
    cur.close()
    print(f"  ✅ Ingested {inserted} login events")

def ingest_provisioning_events(admin, conn):
    print("\n[*] Ingesting provisioning events...")
    admin_events = admin.get_admin_events(query={"max": 200})
    cur = conn.cursor()
    inserted = 0
    for e in admin_events:
        resource_type = e.get("resourceType", "")
        operation = e.get("operationType", "")
        if resource_type not in ("USER", "REALM_ROLE_MAPPING"):
            continue
        action_type = {
            "CREATE": "PROVISION",
            "UPDATE": "MODIFY",
            "DELETE": "DEPROVISION",
        }.get(operation, operation)
        cur.execute("""
            INSERT INTO iam_audit.provisioning_log
                (action_time, action_type, performed_by,
                 target_username, target_role, compliance_ref)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            datetime.fromtimestamp(e.get("time", 0) / 1000, tz=timezone.utc),
            action_type,
            e.get("authDetails", {}).get("userId", "system"),
            e.get("resourcePath", "").split("/")[-1],
            resource_type,
            "PCI DSS 8.2.4 / SOC 2 CC6.2, CC6.3 / ISO A.9.2",
        ))
        inserted += 1
    conn.commit()
    cur.close()
    print(f"  ✅ Ingested {inserted} provisioning events")

def ingest_session_snapshots(admin, conn):
    print("\n[*] Ingesting session snapshots...")
    users = admin.get_users()
    cur = conn.cursor()
    inserted = 0
    for user in users:
        sessions = admin.get_sessions(user_id=user["id"])
        for s in sessions:
            cur.execute("""
                INSERT INTO iam_audit.session_snapshots
                    (snapshot_time, username, email, session_id,
                     ip_address, session_start, last_access)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                datetime.now(tz=timezone.utc),
                user.get("username"),
                user.get("email"),
                s.get("id"),
                s.get("ipAddress"),
                datetime.fromtimestamp(
                    s.get("start", 0) / 1000, tz=timezone.utc),
                datetime.fromtimestamp(
                    s.get("lastAccess", 0) / 1000, tz=timezone.utc),
            ))
            inserted += 1
    conn.commit()
    cur.close()
    print(f"  ✅ Ingested {inserted} session snapshots")

def print_summary(conn):
    print("\n[*] iam_audit table counts:")
    cur = conn.cursor()
    for table in ["access_events", "provisioning_log", "session_snapshots"]:
        cur.execute(f"SELECT COUNT(*) FROM iam_audit.{table}")
        count = cur.fetchone()[0]
        print(f"  {table}: {count} rows")
    cur.close()

def main():
    print("=" * 60)
    print("  Keycloak → PostgreSQL Audit Ingest")
    print(f"  Realm: {KC_REALM}")
    print(f"  Time:  {datetime.now().isoformat()}")
    print("=" * 60)
    admin = get_admin_client(KC_REALM)
    conn = get_db_connection()
    try:
        ingest_login_events(admin, conn)
        ingest_provisioning_events(admin, conn)
        ingest_session_snapshots(admin, conn)
        print_summary(conn)
    finally:
        conn.close()
    print("\n✅ Ingest complete")

if __name__ == "__main__":
    main()