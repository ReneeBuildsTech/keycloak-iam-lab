"""
kc_config.py
------------
Shared configuration and Keycloak admin client factory.
All scripts import from here.
"""
import os
from pathlib import Path
import urllib3
from dotenv import load_dotenv
from keycloak import KeycloakAdmin, KeycloakOpenIDConnection

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")

KC_URL        = os.getenv("KC_URL", "https://localhost:8443")
KC_REALM      = os.getenv("KC_REALM", "fintech-lab")
KC_ADMIN_USER = os.getenv("KC_ADMIN_USER", "admin")
KC_ADMIN_PASS = os.getenv("KC_ADMIN_PASSWORD")

def get_admin_client(realm_name: str = "master") -> KeycloakAdmin:
    """
    Returns an authenticated KeycloakAdmin client.
    Authenticates via master realm, operates on target realm.
    """
    connection = KeycloakOpenIDConnection(
        server_url=KC_URL,
        username=KC_ADMIN_USER,
        password=KC_ADMIN_PASS,
        realm_name=realm_name,
        user_realm_name="master",
        client_id="admin-cli",
        verify=False
    )
    return KeycloakAdmin(connection=connection)