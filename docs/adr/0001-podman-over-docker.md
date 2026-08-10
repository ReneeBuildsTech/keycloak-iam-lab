# ADR-0001: Podman over Docker for container runtime

**Status:** Accepted

## Context

Keycloak needs a container runtime on the RHEL 10 host. Docker is the more commonly documented option in Keycloak's own quickstart guides, but RHEL 10 ships with Podman as its supported container tooling, and the platform's broader security posture (SELinux enforcing, no long-lived privileged daemon) favors a rootless runtime.

## Decision

Run Keycloak via rootless Podman (`podman run`, no `--privileged`), with SELinux volume labeling (`:Z`) on any mounted paths, rather than installing Docker Engine.

## Consequences

- No long-lived root daemon (`dockerd`) — Podman's fork-exec model means there's no single process whose compromise grants root across every container.
- SELinux `:Z` labeling is required on volume mounts for the container to read/write host paths under enforcing mode — this is Podman/SELinux-specific ceremony that a Docker-based writeup wouldn't need, and it's documented in `scripts/harden_keycloak.sh` and the Quick Start.
- `keycloak-net` (a Podman bridge network) plays the same role a Docker user-defined bridge would — no functional loss versus Docker for this project's needs.
- Anyone following a generic Keycloak-on-Docker tutorial will need to translate `docker run` flags to `podman run` equivalents; largely 1:1, documented in this repo's own Quick Start instead of relying on upstream Docker-oriented docs.
