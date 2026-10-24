#!/usr/bin/env python3
"""
kc_provision.py
---------------
Automates Keycloak realm configuration, user provisioning,
role assignment, and OIDC/SAML client setup via Admin REST API.

Compliance mapping:
  PCI DSS v4.0 Req 7.2   Least privilege access control
  PCI DSS v4.0 Req 8.2   User account lifecycle management
  PCI DSS v4.0 Req 8.2.1 Unique IDs for all users
  ISO 27001 A.9.2         User access provisioning
  NIST 800-53 AC-2        Account management
  SOC 2 CC6.2             Registration and authorization of new users
"""
import json
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
from kc_config import get_admin_client, KC_REALM
from keycloak.exceptions import KeycloakGetError, KeycloakPostError

USERS_TO_PROVISION = [
    {
        "username": "alice.finance",
        "email": "alice@fintech-lab.local",
        "firstName": "Alice",
        "lastName": "Finance",
        "enabled": True,
        "roles": ["finance-analyst"],
        "password": "REDACTED_PASSWORD",
        "attributes": {
            "department": ["Finance"],
            "employee_id": ["EMP001"],
            "cost_center": ["CC-FIN-01"],
            "pci_scope": ["true"],
        }
    },
    {
        "username": "bob.admin",
        "email": "bob@fintech-lab.local",
        "firstName": "Bob",
        "lastName": "Admin",
        "enabled": True,
        "roles": ["finance-admin"],
        "password": "REDACTED_PASSWORD",
        "attributes": {
            "department": ["IT Security"],
            "employee_id": ["EMP002"],
            "cost_center": ["CC-IT-01"],
            "pci_scope": ["true"],
            "privileged_user": ["true"],
        }
    },
    {
        "username": "carol.audit",
        "email": "carol@fintech-lab.local",
        "firstName": "Carol",
        "lastName": "Audit",
        "enabled": True,
        "roles": ["audit-viewer"],
        "password": "REDACTED_PASSWORD",
        "attributes": {
            "department": ["Internal Audit"],
            "employee_id": ["EMP003"],
            "cost_center": ["CC-AUD-01"],
            "pci_scope": ["false"],
        }
    },
]

ROLES_TO_CREATE = [
    {
        "name": "finance-analyst",
        "description": "Read-only access to financial reports. PCI DSS Req 7.2.1",
    },
    {
        "name": "finance-admin",
        "description": "Write access to financial systems. SOX privileged account. PCI DSS Req 7.2.2",
    },
    {
        "name": "audit-viewer",
        "description": "Read-only audit log access. SOX ITGC CC7.2",
    },
]

OIDC_CLIENT = {
    "clientId": "oidc-web-app",
    "name": "Fintech OIDC Web Application",
    "description": "OIDC client for fintech portal. PCI DSS Req 8.6",
    "enabled": True,
    "publicClient": False,
    "standardFlowEnabled": True,
    "directAccessGrantsEnabled": True,
    "serviceAccountsEnabled": True,
    "authorizationServicesEnabled": True,
    "protocol": "openid-connect",
    "redirectUris": ["https://localhost:3000/*"],
    "webOrigins": ["https://localhost:3000"],
    "attributes": {
        "access.token.lifespan": "300",
        "client.session.idle.timeout": "900",
        "pkce.code.challenge.method": "S256",
    }
}

# ADR-0003: dual OIDC + SAML support. clientId matches the ADR's naming
# ("saml-sp") rather than the URL-style clientId used in the earlier
# manually-console-configured client — that one was never captured in code
# or export, which is exactly the gap this function closes.
SAML_CLIENT = {
    "clientId": "saml-sp",
    "name": "Fintech SAML Service Provider",
    "description": "SAML 2.0 SP-initiated SSO client. ADR-0003",
    "enabled": True,
    "protocol": "saml",
    "publicClient": True,
    "standardFlowEnabled": True,
    "redirectUris": ["https://localhost:3001/*"],
    "attributes": {
        "saml.force.post.binding": "true",
        "saml.server.signature": "true",
        "saml.client.signature": "true",
        "saml.authnstatement": "true",
        "saml.signature.algorithm": "RSA_SHA256",
        "saml_name_id_format": "username",
    },
}

def ensure_realm_security_settings(admin):
    print("\n[*] Applying realm security settings...")
    admin.update_realm(
        realm_name=KC_REALM,
        payload={
            "bruteForceProtected": True,
            "permanentLockout": False,
            "maxFailureWaitSeconds": 1800,
            "minimumQuickLoginWaitSeconds": 60,
            "waitIncrementSeconds": 1800,
            "quickLoginCheckMilliSeconds": 1000,
            "maxDeltaTimeSeconds": 43200,
            "failureFactor": 5,
            "accessTokenLifespan": 300,
            "ssoSessionIdleTimeout": 1800,
            "ssoSessionMaxLifespan": 36000,
            "offlineSessionIdleTimeout": 2592000,
            "eventsEnabled": True,
            "adminEventsEnabled": True,
            "adminEventsDetailsEnabled": True,
        }
    )
    print("  ✅ Realm security settings applied")

def create_roles(admin):
    print("\n[*] Creating realm roles...")
    existing = {r["name"] for r in admin.get_realm_roles()}
    for role in ROLES_TO_CREATE:
        if role["name"] in existing:
            print(f"  ⏭  Role already exists: {role['name']}")
            continue
        admin.create_realm_role(payload=role)
        print(f"  ✅ Created role: {role['name']}")

def provision_user(admin, user_def: dict):
    username = user_def["username"]
    existing = admin.get_users({"username": username})
    if existing:
        print(f"  ⏭  User already exists: {username}")
        return existing[0]["id"]
    user_payload = {
        "username": username,
        "email": user_def["email"],
        "firstName": user_def["firstName"],
        "lastName": user_def["lastName"],
        "enabled": user_def["enabled"],
        "attributes": user_def.get("attributes", {}),
        # MFA enforcement — PCI DSS Req 8.4.2. Set at creation, not as a
        # separate bolt-on step, so it can't be skipped by running only
        # part of the Joiner workflow.
        "requiredActions": ["CONFIGURE_TOTP"],
    }
    user_id = admin.create_user(user_payload)
    print(f"  ✅ Created user: {username} (ID: {user_id[:8]}...)")
    admin.set_user_password(
        user_id=user_id,
        password=user_def["password"],
        temporary=False
    )
    print(f"  ✅ Password set for: {username}")
    for role_name in user_def.get("roles", []):
        role = admin.get_realm_role(role_name)
        admin.assign_realm_roles(user_id=user_id, roles=[role])
        print(f"  ✅ Role '{role_name}' assigned to: {username}")
    return user_id

def enforce_browser_flow_totp(admin):
    """
    Requires the OTP execution step in the browser auth flow, so TOTP is
    enforced at login for every user in the realm — not just newly
    provisioned ones. Shared with enforce_totp.py, which re-runs this
    (idempotently) against users that predate this control.
    """
    print("\n[*] Enforcing TOTP in browser authentication flow...")
    flows = admin.get_authentication_flow_executions("browser")
    for flow in flows:
        if "otp" in flow.get("providerId", "").lower():
            admin.update_authentication_flow_executions(
                payload={"id": flow["id"], "requirement": "REQUIRED"},
                flow_alias="browser",
            )
            print(f"  ✅ OTP flow REQUIRED: {flow['displayName']}")

def create_oidc_client(admin):
    print("\n[*] Creating OIDC client...")
    existing = [c for c in admin.get_clients() if c.get("clientId") == OIDC_CLIENT["clientId"]]
    if existing:
        print(f"  ⏭  OIDC client already exists: {OIDC_CLIENT['clientId']}")
        return existing[0]["id"]
    client_id = admin.create_client(OIDC_CLIENT)
    print(f"  ✅ OIDC client created: {OIDC_CLIENT['clientId']}")
    print("Client secret not printed. Read it in the admin console under Clients, oidc-web-app, Credentials.")
    return client_id

def create_saml_client(admin):
    """
    Creates the saml-sp client described in ADR-0003. Unlike a client
    created through the admin console, creating one via the Admin REST API
    does NOT auto-generate a signing keypair — so this explicitly triggers
    key generation afterward. That also means every environment that runs
    this gets its own fresh signing key; keys are never carried between
    environments (see k8s/README.md — the old exported key from the
    Podman-based instance is intentionally never referenced here).
    """
    print("\n[*] Creating SAML client...")
    existing = [c for c in admin.get_clients() if c.get("clientId") == SAML_CLIENT["clientId"]]
    if existing:
        print(f"  ⏭  SAML client already exists: {SAML_CLIENT['clientId']}")
        return existing[0]["id"]
    client_id = admin.create_client(SAML_CLIENT)
    print(f"  ✅ SAML client created: {SAML_CLIENT['clientId']}")

    generate_url = f"admin/realms/{KC_REALM}/clients/{client_id}/certificates/saml.signing/generate"
    admin.connection.raw_post(generate_url, data="")
    key_info = admin.get_client_certificate_key_info(client_id, "saml.signing")
    cert_preview = key_info.get("certificate", "")[:40]
    print(f"  ✅ Fresh SAML signing key generated (cert: {cert_preview}...)")
    return client_id

def export_realm(admin):
    print("\n[*] Exporting realm configuration...")
    realm = admin.get_realm(KC_REALM)
    export_path = os.path.join(
        os.path.dirname(__file__), "..", "config", f"{KC_REALM}-export.json"
    )
    with open(export_path, "w") as f:
        json.dump(realm, f, indent=2)
    print(f"  ✅ Realm exported to: {export_path}")

def main():
    print("=" * 60)
    print("  Keycloak IAM Provisioner")
    print(f"  Realm: {KC_REALM}")
    print("=" * 60)
    admin = get_admin_client(realm_name=KC_REALM)
    ensure_realm_security_settings(admin)
    create_roles(admin)
    print("\n[*] Provisioning users (Joiner workflow)...")
    for user_def in USERS_TO_PROVISION:
        provision_user(admin, user_def)
    enforce_browser_flow_totp(admin)
    create_oidc_client(admin)
    create_saml_client(admin)
    export_realm(admin)
    print("\n" + "=" * 60)
    print("  ✅ Provisioning complete")
    print("=" * 60)

if __name__ == "__main__":
    main()