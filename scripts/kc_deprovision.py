#!/usr/bin/env python3
"""
kc_deprovision.py
-----------------
Implements the Leaver workflow — disables or removes user accounts
when employees are terminated.

Usage:
  python3 kc_deprovision.py --disable alice.finance
  python3 kc_deprovision.py --remove alice.finance
  python3 kc_deprovision.py --audit-inactive --days 90

Compliance mapping:
  PCI DSS v4.0 Req 8.2.6   Inactive accounts: 90-day report (report only; --disable is separate)
  PCI DSS v4.0 Req 8.2.5   Disable accounts of terminated users and revoke sessions in the same run
  ISO 27001 A.9.2.6         Access removal on termination
  NIST 800-53 AC-2          Account management (termination)
  SOC 2 CC6.3               Remove access no longer required
"""
import argparse
import sys
import os
from datetime import datetime, timezone, timedelta
sys.path.insert(0, os.path.dirname(__file__))
from kc_config import get_admin_client, KC_REALM

def disable_user(admin, username: str):
    users = admin.get_users({"username": username})
    if not users:
        print(f"  ❌ User not found: {username}")
        return
    user = users[0]
    user_id = user["id"]
    if not user.get("enabled"):
        print(f"  ⏭  Already disabled: {username}")
        return
    admin.update_user(user_id=user_id, payload={"enabled": False})
    print(f"  ✅ Disabled user: {username} (ID: {user_id[:8]}...)")
    admin.user_logout(user_id=user_id)
    print(f"  ✅ All sessions revoked for: {username}")
    print(f"  📋 Audit: {username} disabled at {datetime.now(timezone.utc).isoformat()}")
    print(f"  📋 Compliance: PCI DSS Req 8.2.6 | ISO 27001 A.9.2.6")

def remove_user(admin, username: str):
    users = admin.get_users({"username": username})
    if not users:
        print(f"  ❌ User not found: {username}")
        return
    user_id = users[0]["id"]
    admin.update_user(user_id=user_id, payload={"enabled": False})
    admin.user_logout(user_id=user_id)
    admin.delete_user(user_id=user_id)
    print(f"  ✅ Removed user: {username}")
    print(f"  📋 Compliance: PCI DSS Req 8.2.4 | NIST AC-2(j)")

def audit_inactive_users(admin, inactive_days: int = 90):
    cutoff_ms = int(
        (datetime.now(timezone.utc) - timedelta(days=inactive_days)).timestamp() * 1000
    )
    users = admin.get_users()
    inactive = []
    for user in users:
        created_ms = user.get("createdTimestamp", 0)
        sessions = admin.get_sessions(user_id=user["id"])
        last_login_ms = max(
            (s.get("lastAccess", 0) for s in sessions), default=created_ms
        )
        if last_login_ms < cutoff_ms:
            inactive.append({
                "username": user.get("username"),
                "email": user.get("email"),
                "enabled": user.get("enabled"),
                "last_login_ms": last_login_ms,
                "last_login": datetime.fromtimestamp(
                    last_login_ms / 1000).isoformat() if last_login_ms else "Never",
                "days_inactive": int(
                    (datetime.now(timezone.utc).timestamp() * 1000 - last_login_ms)
                    / (1000 * 60 * 60 * 24)
                ),
                "action_required": "DISABLE/REMOVE" if user.get("enabled") else "ALREADY_DISABLED",
            })
    print(f"\n{'='*60}")
    print(f"  Inactive Users (>{inactive_days} days) — PCI DSS Req 8.2.4")
    print(f"{'='*60}")
    if not inactive:
        print("  ✅ No inactive users found")
    else:
        for u in inactive:
            print(f"  ⚠  {u['username']:25} | Last login: {u['last_login']} "
                  f"| Days: {u['days_inactive']} | Action: {u['action_required']}")
    return inactive

def main():
    parser = argparse.ArgumentParser(description="Keycloak Leaver Workflow")
    parser.add_argument("--disable", type=str, help="Disable a user by username")
    parser.add_argument("--remove", type=str, help="Remove a user by username")
    parser.add_argument("--audit-inactive", action="store_true", help="Report inactive users")
    parser.add_argument("--days", type=int, default=90,
                        help="Inactive threshold in days (default: 90)")
    args = parser.parse_args()
    admin = get_admin_client(realm_name=KC_REALM)
    if args.disable:
        print(f"\n[*] Disabling user: {args.disable}")
        disable_user(admin, args.disable)
    if args.remove:
        confirm = input(f"\n⚠  Permanently remove '{args.remove}'? This is irreversible. [yes/N]: ")
        if confirm.strip().lower() == "yes":
            remove_user(admin, args.remove)
        else:
            print("  Aborted.")
    if args.audit_inactive:
        print(f"\n[*] Auditing inactive users (threshold: {args.days} days)...")
        audit_inactive_users(admin, inactive_days=args.days)
    if not any(vars(args).values()):
        parser.print_help()

if __name__ == "__main__":
    main()