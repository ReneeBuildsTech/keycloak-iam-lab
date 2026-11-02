# ADR-0001: Podman over Docker for container runtime

**Status:** Accepted

## Context

Keycloak needs a container runtime on the RHEL 10 host. Docker is the more commonly documented option in Keycloak's own quickstart guides, but RHEL 10 ships with Podman as its supported container tooling, and the platform's broader security posture (SELinux enforcing, no long-lived privileged daemon) favors a rootless runtime.

## Decision

Run Keycloak via rootless Podman (`podman run`, no `--privileged`), with SELinux volume labeling (`:Z`) on any mounted paths, rather than installing Docker Engine.

## Consequences

- No long-lived root daemon (`dockerd`) — Podman's fork-exec model means there's no single process whose compromise grants root across every container.
- SELinux `:Z` labeling is required on volume mounts for the container to read/write host paths under enforcing mode — this is Podman/SELinux-specific ceremony that a Docker-based writeup wouldn't need, and it's documented in the README Quick Start.
- `keycloak-net` (a Podman bridge network) plays the same role a Docker user-defined bridge would — no functional loss versus Docker for this project's needs.
- Anyone following a generic Keycloak-on-Docker tutorial will need to translate `docker run` flags to `podman run` equivalents; largely 1:1, documented in this repo's own Quick Start instead of relying on upstream Docker-oriented docs.

## Addendum: 2026-08-20 — `label=disable` instead of `:Z` for the Jenkins podman-socket mount

Wave 2 (observability-and-hardening) mounts the host's rootless Podman
socket into the `jenkins` container so Jenkins pipelines can build and
run containers without a nested dockerd
(`/run/user/1000/podman/podman.sock:/var/run/docker.sock`, see
`jenkins/run.sh`). That mount uses `--security-opt label=disable`
instead of this ADR's usual `:Z` volume labeling.

`:Z` relabels the mounted path for exclusive access by the one
container using it, which is the right call for a directory Podman
fully owns as a bind mount or named volume. It's the wrong call for a
live Unix socket file that belongs to another long-running process —
the host user's own `podman.socket` systemd user service. Relabeling
it would contend with (and risks breaking) the host session's own
ability to use that same socket outside of Jenkins. `label=disable`
instead drops SELinux separation for the Jenkins container specifically,
scoped to that one container rather than relabeling shared host state.

This is a deliberate, scoped deviation from the `:Z` convention above —
not a rejection of it. `:Z`/`:z` remain the default for any future
Podman volume/bind mount in this project; `label=disable` is reserved
for this specific live-socket case.
