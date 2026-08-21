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
#                                            1000 (user), matching the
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
#   - kubeconfig source changed from /home/user/jenkins-kubeconfig/config
#     (a cluster-admin copy of /etc/rancher/k3s/k3s.yaml — same creds,
#     only the server IP differed) to config-scoped, a bound
#     ServiceAccount token for the namespaced jenkins-deployer identity
#     (see k8s/rbac/jenkins-deployer.yaml in grc-access-ai and
#     docs/WAVE2_BUILD_LOG.md here for the audit this was scoped from).
#     The old cluster-admin file is left on disk, unmounted, as a
#     rollback fallback — not deleted as part of this change.
set -euo pipefail

podman run -d --name jenkins \
  --userns=keep-id \
  --security-opt label=disable \
  --network=host \
  -e JAVA_OPTS="-Dhudson.plugins.git.GitSCM.ALLOW_LOCAL_CHECKOUT=true" \
  -v jenkins_home:/var/jenkins_home \
  -v /run/user/1000/podman/podman.sock:/var/run/docker.sock \
  -v /home/user/jenkins-kubeconfig/config-scoped:/var/jenkins_home/.kube/config:ro \
  -v /home/user/grc-access-ai:/home/user/grc-access-ai:ro \
  -v /run/k3s/containerd/containerd.sock:/run/k3s/containerd/containerd.sock \
  --restart=on-failure \
  localhost/jenkins-agent:latest
