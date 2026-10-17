#!/usr/bin/env bash
# Authoritative launcher for the `jenkins` container on this host.
#
# Previously this container was started by hand from shell history with
# no persisted script (verified: no systemd/quadlet unit existed under
# ~/.config/containers/systemd or /etc/containers/systemd before this).
# This script replaces that tribal-knowledge command as the source of
# truth for Wave 2 (observability-and-hardening) onward.
#
# Wave 2 changes from the prior root-based command:
#   - dropped `--user root`               — image now runs as its default
#                                            non-root `jenkins` user (UID
#                                            1000 in-image)
#   - added `--userns=keep-id`            — maps `jenkins` (container UID
#                                            1000) directly onto host UID
#                                            1000 ($USER), matching the
#                                            owner of the podman socket
#                                            and the jenkins_home volume
#                                            (see docs/adr/0001-podman-over-docker.md
#                                            addendum for why this UID
#                                            match matters)
#   - added `--security-opt label=disable` — SELinux fix proven necessary
#                                            for the live podman-socket
#                                            mount; see ADR-0001 addendum
#   - kubeconfig mount destination changed from /root/.kube/config to
#     /var/jenkins_home/.kube/config — the non-root `jenkins` user's HOME
#     is /var/jenkins_home, not /root, so kubectl looks for its config
#     there by default (confirmed via `podman run --entrypoint sh ...
#     echo $HOME` against the built image)
#   - kubeconfig source changed from /home/$USER/jenkins-kubeconfig/config
#     (a cluster-admin copy of /etc/rancher/k3s/k3s.yaml — same creds,
#     only the server IP differed) to config-scoped, a bound
#     ServiceAccount token for the namespaced jenkins-deployer identity
#     (see k8s/rbac/jenkins-deployer.yaml in grc-access-ai and
#     docs/WAVE2_BUILD_LOG.md here for the audit this was scoped from).
#     The old cluster-admin file is left on disk, unmounted, as a
#     rollback fallback — not deleted as part of this change.
#   - added `--group-add keep-groups` — forwards $USER's real host
#     supplementary groups (specifically the new `containerd` group,
#     gid 1002) into the container's actual process group list. This
#     is what lets the non-root `jenkins` user reach
#     /run/k3s/containerd/containerd.sock (now group-owned by
#     `containerd`, via the k3s containerd config template — see
#     docs/WAVE2_BUILD_LOG.md). A scoped-sudo approach was tried first
#     and found structurally non-viable: rootless Podman's
#     --userns=keep-id means container "root" (what sudo escalates to)
#     maps to an unprivileged host subuid, never real host root, so no
#     amount of sudo configuration could ever satisfy the socket's
#     root:root ownership. Group membership doesn't have that problem —
#     keep-groups passes real host GIDs through unchanged, no user-
#     namespace remapping involved.
set -euo pipefail

podman run -d --name jenkins \
  --userns=keep-id \
  --group-add keep-groups \
  --security-opt label=disable \
  --network=host \
  -e JAVA_OPTS="-Dhudson.plugins.git.GitSCM.ALLOW_LOCAL_CHECKOUT=true" \
  -v jenkins_home:/var/jenkins_home \
  -v /run/user/1000/podman/podman.sock:/var/run/docker.sock \
  -v /home/$USER/jenkins-kubeconfig/config-scoped:/var/jenkins_home/.kube/config:ro \
  -v /home/$USER/grc-access-ai:/home/$USER/grc-access-ai:ro \
  -v /run/k3s/containerd/containerd.sock:/run/k3s/containerd/containerd.sock \
  --restart=on-failure \
  localhost/jenkins-agent:latest
