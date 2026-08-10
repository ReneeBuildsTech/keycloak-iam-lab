# ADR-0003: Support both OIDC and SAML clients in the same realm

**Status:** Accepted

## Context

Real enterprise identity estates rarely standardize on a single federation protocol — modern web apps typically use OIDC, while a meaningful number of legacy or third-party enterprise SaaS integrations still require SAML 2.0. Demonstrating only one protocol would understate what a working IAM lab needs to show, and this repo's stated goal is to replicate the identity foundation of a real IdP (Entra ID / SailPoint-equivalent), not a single-protocol demo.

## Decision

Configure the `fintech-lab` realm with two clients: `oidc-web-app` (OIDC, PKCE required, no implicit flow) and `saml-sp` (SAML 2.0, SP-initiated SSO), both issued by the same Keycloak realm and subject to the same RBAC roles, MFA policy, and brute-force protection.

## Consequences

- One realm, one set of identities, one MFA/lockout policy enforced consistently regardless of which protocol a given relying-party integration uses — closer to how a real enterprise IdP is actually configured than a protocol-specific toy example.
- PKCE is required on the OIDC client specifically to eliminate authorization-code interception risk (NIST IA-2(12)) — a deliberate hardening choice, not the OIDC library's default.
- Maintaining two client configurations (and two sets of realm-export JSON, two integration test paths conceptually) is more surface area than a single-protocol project — accepted as the cost of demonstrating the more realistic scenario.
- `config/fintech-lab-export.json` is the single source of truth for both client configs, keeping the dual-protocol setup in one reviewable file rather than scattered across separate exports.
