# ADR-0003: Support both OIDC and SAML clients in the same realm

**Status:** Accepted

## Context

Real enterprise identity estates rarely standardize on a single federation protocol — modern web apps typically use OIDC, while a meaningful number of legacy or third-party enterprise SaaS integrations still require SAML 2.0. Demonstrating only one protocol would understate what a working IAM lab needs to show, and this repo's stated goal is to replicate the identity foundation of a real IdP (Entra ID / SailPoint-equivalent), not a single-protocol demo.

## Decision

Configure the `fintech-lab` realm with two clients: `oidc-web-app` (OIDC, PKCE required, no implicit flow) and `saml-sp` (SAML 2.0, SP-initiated SSO), both issued by the same Keycloak realm and subject to the same RBAC roles, MFA policy, and brute-force protection.

## Consequences

- One realm, one set of identities and one realm-level lockout policy for both clients; the OTP step is required in the browser flow only. This is closer to how a real enterprise IdP is actually configured than a protocol-specific toy example.
- PKCE is required on the OIDC client specifically to mitigate authorization-code interception risk — a deliberate hardening choice, not the OIDC library's default.
- Maintaining two client configurations (two client definitions in `scripts/kc_provision.py` and two integration test paths conceptually) is more surface area than a single-protocol project — accepted as the cost of demonstrating the more realistic scenario.
- `scripts/kc_provision.py` (`OIDC_CLIENT`, `SAML_CLIENT`) is the source of truth for both client configurations; `config/fintech-lab-export.json` is a realm-settings export and holds no clients.
