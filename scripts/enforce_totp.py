from kc_config import get_admin_client

def enforce_totp_all_users():
    kc = get_admin_client(realm_name='fintech-lab')
    users = kc.get_users({})
    for user in users:
        if user['username'] == 'admin':
            continue
        kc.update_user(user['id'], {'requiredActions': ['CONFIGURE_TOTP']})
        print(f"TOTP required: {user['username']}")

def enforce_browser_flow_totp():
    kc = get_admin_client(realm_name='fintech-lab')
    flows = kc.get_authentication_flow_executions('browser')
    for flow in flows:
        if 'otp' in flow.get('providerId', '').lower():
            kc.update_authentication_flow_executions(
                'browser', {'id': flow['id'], 'requirement': 'REQUIRED'}
            )
            print(f"OTP flow REQUIRED: {flow['displayName']}")

if __name__ == '__main__':
    enforce_totp_all_users()
    enforce_browser_flow_totp()
    print('TOTP enforcement complete.')
