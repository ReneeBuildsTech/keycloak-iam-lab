FROM docker.io/jenkins/jenkins:lts-jdk17
# Confirmed against `podman images` / the live `jenkins` container — matches
# the image and tag already in use on this host.

USER root

# --- kubectl ---
# Pinned to a specific version rather than "stable" — avoids silent drift
# between rebuilds, matching this project's Postgres version-pin precedent.
ARG KUBECTL_VERSION=v1.31.0
RUN curl -fsSLO "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
    && install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl \
    && rm kubectl

# --- docker CLI ---
# On this base image's Debian release (13/trixie), `docker.io` no longer
# bundles the `docker` client binary — it only pulls in dockerd,
# docker-proxy, and docker-init (confirmed: docker.io installed cleanly
# but `docker` was missing from $PATH; `dpkg -L docker.io` showed no
# /usr/bin/docker). The CLI is now a separate `docker-cli` package. We
# still don't need dockerd itself — Jenkins talks to the host's rootless
# Podman socket — but `docker.io` is left in place since removing it
# wasn't necessary to fix the missing CLI, and no dockerd process is
# ever started in this image regardless of what's installed.
#
# --- docker buildx plugin ---
# The Jenkinsfile's Build stage runs `docker build --load`, which is a
# Buildx-only flag (confirmed live in build #11: "unknown flag: --load"
# against the legacy builder that docker-cli falls back to without
# buildx). Debian's own repo (this Dockerfile does not add Docker's
# official apt repo) names the package `docker-buildx`, NOT
# `docker-buildx-plugin` — that longer name is Docker's official-repo
# naming and does not exist here (confirmed via `apt-cache search
# buildx` against this exact base image; `apt-cache policy
# docker-buildx-plugin` returned nothing). It installs the CLI plugin to
# /usr/libexec/docker/cli-plugins, outside /var/jenkins_home, so it
# isn't shadowed by the jenkins_home volume mount at container start.
#
# Verified empirically (throwaway container, same socket-mount pattern
# as run.sh, against the real grc-access-ai repo) that installing the
# package alone is sufficient — no `docker buildx create --use` step
# needed. Buildx auto-registers a default `docker-container` builder as
# soon as the plugin is present, and that builder lazily bootstraps its
# own BuildKit container on first `docker build` invocation, which
# worked fine against Podman's Docker-compat socket. (This also rules
# out baking a manual `buildx create --use` into this Dockerfile via
# RUN: even if it were needed, buildx's builder config lives under
# $HOME/.docker/buildx, i.e. /var/jenkins_home/.docker/buildx for the
# jenkins user — anything written there at image-build time would be
# shadowed by the jenkins_home named volume at container start anyway.)
RUN apt-get update \
    && apt-get install -y --no-install-recommends docker.io docker-cli docker-buildx python3 python3-venv \
    && rm -rf /var/lib/apt/lists/*
# Confirmed: base image is Debian-based, apt-get is correct (Alpine variant
# not in use on this host).

# --- podman socket access ---
# Do NOT add `usermod -aG podman jenkins` here — verified against the
# already-running `jenkins` container that this doesn't touch the real
# problem. Group membership is irrelevant because the failure happens at
# the UID-namespace layer, before Linux DAC/group checks are even reached:
# rootless Podman's default userns maps container UID 0 -> host UID 1000
# (the socket owner), but maps any other container UID, including
# `jenkins` (UID 1000 in this image), to an unrelated subordinate UID from
# /etc/subuid. No amount of group membership baked into the image changes
# that mapping.
#
# Both real fixes are `podman run` flags, not Dockerfile instructions:
#
#   podman run \
#     --userns=keep-id \
#     --security-opt label=disable \
#     -v /run/user/1000/podman/podman.sock:/var/run/docker.sock \
#     ...
#
# --userns=keep-id maps the `jenkins` user's UID 1000 in the container
# directly onto host UID 1000, so it matches the socket's owner without
# running the container as root.
#
# --security-opt label=disable is the SELinux fix already proven on this
# host's live `jenkins` container (checked via `podman inspect jenkins`).
# It's used instead of this repo's usual `:Z` mount labeling (see
# docs/adr/0001-podman-over-docker.md) because the socket is a live file
# in another process's active runtime dir — relabeling it with `:Z` is
# exclusive and risks breaking the host session's own access to it.
#
# The live container today instead runs as `--user root` with the default
# namespace mapping (root -> host UID 1000) and no --userns flag. That
# works too, but `--userns=keep-id` + `USER jenkins` below is the
# less-privileged option and is what this image is built to use.

USER jenkins
