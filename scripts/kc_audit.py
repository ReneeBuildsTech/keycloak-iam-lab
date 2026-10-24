#!/usr/bin/env python3
"""
kc_audit.py
-----------
Queries Keycloak Admin API for session data, login events,
admin events, and generates an audit report.

Compliance mapping:
  PCI DSS v4.0 Req 10.2   Audit log events
  PCI DSS v4.0 Req 10.4.1 Audit log review (on-demand reports, not scheduled)
  SOC 2 CC7.2              Monitoring for anomalies and security events (on-demand reports; no alerting)
  NIST 800-53 AU-2         Event logging
  ISO 27001 A.12.4         Logging and monitoring
"""
import csv
import json
import os
import sys
from datetime import datetime
sys.path.insert(0, os.path.dirname(__file__))
from kc_config import get_admin_client, KC_REALM

def get_active_sessions(admin) -> list:
    sessions = []
    users = admin.get_users()
    for user in users:
        user_sessions = admin.get_sessions(user_id=user["id"])
        for s in user_sessions:
            sessions.append({
                "user_id": user["id"],
                "username": user.get("username"),
                "email": user.get("email"),
                "session_id": s.get("id"),
                "ip_address": s.get("ipAddress"),
                "start_ms": s.get("start"),
                "last_access_ms": s.get("lastAccess"),
                "start_human": datetime.fromtimestamp(
                    s.get("start", 0) / 1000).isoformat() if s.get("start") else "N/A",
                "last_access_human": datetime.fromtimestamp(
                    s.get("lastAccess", 0) / 1000).isoformat() if s.get("lastAccess") else "N/A",
            })
    return sessions

def get_login_events(admin, max_results: int = 500) -> list:
    events = admin.get_events(
        query={"max": max_results}
    )
    return [
        {
            "time": datetime.fromtimestamp(e.get("time", 0) / 1000).isoformat(),
            "type": e.get("type"),
            "realm_id": e.get("realmId"),
            "client_id": e.get("clientId"),
            "user_id": e.get("userId"),
            "ip_address": e.get("ipAddress"),
            "error": e.get("error"),
        }
        for e in events
        if e.get("type") in ("LOGIN", "LOGIN_ERROR", "LOGOUT")
    ]

def get_admin_events(admin, max_results: int = 200) -> list:
    events = admin.get_admin_events(query={"max": max_results})
    return [
        {
            "time": datetime.fromtimestamp(e.get("time", 0) / 1000).isoformat(),
            "operation_type": e.get("operationType"),
            "resource_type": e.get("resourceType"),
            "resource_path": e.get("resourcePath"),
            "auth_realm": e.get("authDetails", {}).get("realmId"),
            "auth_user_id": e.get("authDetails", {}).get("userId"),
            "auth_ip": e.get("authDetails", {}).get("ipAddress"),
            "representation": json.dumps(e.get("representation", {}))[:200],
        }
        for e in events
    ]

def get_users_summary(admin) -> list:
    users = admin.get_users()
    summary = []
    for u in users:
        roles = admin.get_composite_realm_roles_of_user(u["id"])
        role_names = [r["name"] for r in roles if not r["name"].startswith("default-roles")]
        summary.append({
            "user_id": u["id"],
            "username": u.get("username"),
            "email": u.get("email"),
            "enabled": u.get("enabled"),
            "created_ms": u.get("createdTimestamp"),
            "created_human": datetime.fromtimestamp(
                u.get("createdTimestamp", 0) / 1000).isoformat(),
            "roles": ", ".join(role_names),
            "department": u.get("attributes", {}).get("department", ["N/A"])[0],
            "pci_scope": u.get("attributes", {}).get("pci_scope", ["N/A"])[0],
            "privileged": u.get("attributes", {}).get("privileged_user", ["false"])[0],
        })
    return summary

def save_csv(data: list, filename: str, report_dir: str):
    if not data:
        print(f"  ⚠  No data for: {filename}")
        return
    path = os.path.join(report_dir, filename)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)
    print(f"  ✅ Saved: {path} ({len(data)} rows)")

def print_table(data: list, title: str, max_rows: int = 10):
    if not data:
        print(f"  No data for: {title}")
        return
    print(f"\n{'='*60}")
    print(f"  {title} (showing first {min(max_rows, len(data))} of {len(data)})")
    print(f"{'='*60}")
    cols = list(data[0].keys())
    col_w = {c: max(len(c), max(len(str(r.get(c, "") or "")) for r in data[:max_rows]))
             for c in cols}
    header = " | ".join(c.ljust(col_w[c]) for c in cols)
    print(header)
    print("-+-".join("-" * col_w[c] for c in cols))
    for row in data[:max_rows]:
        print(" | ".join(str(row.get(c, "") or "").ljust(col_w[c]) for c in cols))

def main():
    print("=" * 60)
    print("  Keycloak IAM Audit Report")
    print(f"  Realm: {KC_REALM}")
    print(f"  Generated: {datetime.now().isoformat()}")
    print("=" * 60)
    admin = get_admin_client(realm_name=KC_REALM)
    report_dir = os.path.join(os.path.dirname(__file__), "..", "data", "reports")
    os.makedirs(report_dir, exist_ok=True)
    print("\n[*] Collecting user summary...")
    users = get_users_summary(admin)
    print_table(users, "User Summary — PCI DSS Req 8.2 / ISO 27001 A.9.2")
    save_csv(users, "01_users_summary.csv", report_dir)
    print("\n[*] Collecting active sessions...")
    sessions = get_active_sessions(admin)
    print_table(sessions, "Active Sessions — PCI DSS Req 8.2.8")
    save_csv(sessions, "02_active_sessions.csv", report_dir)
    print("\n[*] Collecting login events...")
    login_events = get_login_events(admin)
    print_table(login_events, "Login Events — PCI DSS Req 10.2.1")
    save_csv(login_events, "03_login_events.csv", report_dir)
    print("\n[*] Collecting admin events...")
    admin_events = get_admin_events(admin)
    print_table(admin_events, "Admin Events — SOC 2 CC7.2 / PCI DSS Req 10.2.1.5")
    save_csv(admin_events, "04_admin_events.csv", report_dir)
    print(f"\n✅ All reports saved to: {report_dir}")

if __name__ == "__main__":
    main()