#!/usr/bin/env python3
"""
enforce_totp.py
----------------
Bulk re-enforcement of CONFIGURE_TOTP for users that predate the fix in
kc_provision.py (new Joiner-workflow users get this set at creation —
see provision_user() there). Run this once against any realm that was
provisioned before that fix, to bring existing users in line.

Shares enforce_browser_flow_totp() with kc_provision.py rather than
duplicating the browser-flow logic.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
from kc_config import get_admin_client, KC_REALM
from kc_provision import enforce_browser_flow_totp

def enforce_totp_all_users(admin):
    users = admin.get_users({})
    for user in users:
        if user["username"] == "admin":
            continue
        admin.update_user(user["id"], {"requiredActions": ["CONFIGURE_TOTP"]})
        print(f"  ✅ TOTP required: {user['username']}")

def main():
    admin = get_admin_client(realm_name=KC_REALM)
    print(f"[*] Bulk TOTP re-enforcement — realm: {KC_REALM}")
    enforce_totp_all_users(admin)
    enforce_browser_flow_totp(admin)
    print("✅ TOTP enforcement complete.")

if __name__ == "__main__":
    main()
