# Wave 2 (observability-and-hardening) — Jenkins container swap

Date: 2026-08-19 / 2026-08-20
Goal: swap the `jenkins` container from a root-based setup to a
non-root, least-privilege one built from `jenkins/Dockerfile`, without
losing existing Jenkins state (jobs, credentials, identity).

## 1. Pre-swap audit of `jenkins_home`

Container was already stopped (`Exited (143)`, 2 days idle) rather than
running, so the audit ran directly against the named volume
(`jenkins_home`, mountpoint
`/home/user/.local/share/containers/storage/volumes/jenkins_home/_data`)
instead of `podman exec`.

Finding: ownership was split across two real host UIDs —

- **6,121 paths** owned by host UID 1000 (user) — written after the
  container had been switched to `--user root` (root-in-rootless-podman
  maps to the real invoking host UID under the *default*, non-keep-id
  namespace).
- **3,502 paths** (later corrected to **3,502**, see below) owned by
  host UID 525287 — `/etc/subuid`'s slot for container UID 1000
  (`user:524288:65536` → UID 1000 lands at 524288+999). These were
  the original Jenkins bootstrap files, written before the switch to
  root, including `identity.key.enc`, `secrets/master.key`,
  `secrets/org.jenkinsci.main.modules.instance_identity.InstanceIdentity.KEY`,
  job/user configs, and init scripts.

This matters because `--userns=keep-id` maps the new container's
non-root `jenkins` user (UID 1000 in-image) directly to host UID 1000
only — it does not inherit root's blanket DAC-override authority across
the whole subordinate-UID range the way the old `--user root` container
implicitly had. Anything left owned by 525287 would have been
unreadable/unwritable by the new container, including Jenkins' own
identity key and credential store.

A first-pass audit run as a plain user under-counted this (3,497 vs the
true 3,502) because `secrets/` itself is `drwx------` owned by 525287 —
plain `find` got `Permission denied` on the directory and silently
skipped its contents, missing `secrets/master.key` and
`secrets/...InstanceIdentity.KEY` specifically. Re-running via `podman
unshare find` (which has DAC-override across the whole rootless
namespace) caught all 3,502.

## 2. Ownership fix — first attempt was wrong, caught and corrected

Backed up the full volume first: `podman unshare tar -czpf` to
`/home/user/jenkins_home_backups/jenkins_home_backup_20260819_222804.tar.gz`
(274MB, 9,629 entries, ownership verified to round-trip correctly on
extraction).

The first proposed fix — `podman unshare chown -R 1000:1000 <path>` —
was run and made things **worse**, not better. Inside a `podman
unshare` shell, `1000` is a *namespace-local* UID, and the rootless
uid_map (`0 → 1000`, `1 → 524288`) means namespace UID 1000 actually
resolves to **real host UID 525287**, not 1000. Running that command
recursively over the whole tree took it from "3,502 broken, 6,121 fine"
to **9,629 broken, 0 fine** — every file that used to be correct got
reassigned to 525287 too.

Caught via direct ground-truth `stat` checks (bypassing any namespace
view) before proceeding to the container swap. Corrected fix, verified
on a throwaway test file first: `podman unshare chown -R 0:0 <path>` —
namespace UID 0 is the one that maps back to real host UID 1000.
Applied to the whole tree, re-verified: all 9,629 entries now real UID
1000, `secrets/` readable directly as `user`, entry count still
matches the backup (9,629 == 9,629).

## 3. Image build

`jenkins/Dockerfile` built and tagged `localhost/jenkins-agent:latest`
(this project's no-registry convention, matching
`localhost/grc-access-ai:latest` / `localhost/pam-sim-rotate-password:latest`).

First build revealed a second Dockerfile bug: the comment claiming
"`docker.io` package pulls in the CLI without the daemon" was wrong for
this base image's Debian release (13/trixie) — `docker.io` there only
installs `dockerd`, `docker-proxy`, and `docker-init`; the `docker`
client binary is a separate `docker-cli` package. Caught during step 5
verification (`docker version` against the mounted socket failed with
`docker: not found`). Fixed by adding `docker-cli` to the Dockerfile's
apt-get line and rebuilding; `jenkins/Dockerfile` now documents why.

## 4/5. Container swap and verification

- Old container renamed `jenkins` → `jenkins-old-root-rollback` (kept,
  not removed — rollback alongside the volume backup).
- No systemd/quadlet unit existed for this container
  (`~/.config/containers/systemd` and `/etc/containers/systemd` both
  empty) — the only prior record of how it was launched was a manual
  `podman run` line in shell history. Replaced that with a persisted,
  version-controlled launcher: `jenkins/run.sh`.
- `run.sh` also fixes a mount that would otherwise have silently broken
  under the new user: the kubeconfig bind mount destination changed
  from `/root/.kube/config` to `/var/jenkins_home/.kube/config`, since
  the non-root `jenkins` user's `$HOME` is `/var/jenkins_home`, not
  `/root` (confirmed via `podman run --entrypoint sh ... echo $HOME`
  against the built image).
- New container started with `--userns=keep-id` and `--security-opt
  label=disable`, same podman-socket mount as before.

Verification, all passed:
```
podman exec jenkins whoami   → jenkins   (not root)
podman exec jenkins id       → uid=1000(jenkins) gid=1000(jenkins)
podman exec jenkins docker version → succeeds against the mounted
    Podman socket (Server: Podman Engine 5.8.2)
podman logs jenkins → "Loaded all jobs" / "Jenkins is fully up and
    running" — confirms the ownership fix is correct in practice, not
    just by stat: Jenkins read its identity key, job configs, and
    credential store fine as the new non-root user.
```

## 6. GRC P1 pipeline end-to-end run

Triggered for real via the Jenkins REST API (`POST /job/grc-access-ai/build`
with an admin API token supplied out-of-band, never written to disk or
logged) once the job's exact path was confirmed from the live job list
(`GET /api/json`) rather than assumed from the repo name — it resolved
to the expected `/job/grc-access-ai`, no folder nesting.

**Build #11, result: FAILURE, duration ~8s.**

- **Lint: passed cleanly.** `pip install -r requirements.txt` and
  `py_compile` both succeeded, no change from before the swap.
- **Test: passed cleanly** (no test files present — same pre-existing
  `WARNING`/non-blocking behavior as before the swap, not a regression).
- **Build: failed, but not at the previously-predicted step.** The
  expectation going into this run was that Build would reach
  `ctr --address /run/k3s/containerd/containerd.sock -n k8s.io images
  import -` and fail there on a root-vs-non-root permission error. It
  didn't get that far. It failed one command earlier, at:
  ```
  docker build --load -t grc-access-ai:11 -t grc-access-ai:latest .
  → unknown flag: --load
  ```
  `--load` is a Buildx-only flag. `jenkins/Dockerfile` installs
  `docker-cli` (fixed in step 3 above, to get the `docker` binary at
  all) but not the `docker-buildx-plugin` package, so `docker build`
  here is the legacy builder, which doesn't understand `--load`. This
  is a distinct, fixable packaging gap — unrelated to the
  containerd.sock/root question below.

**Net effect: the containerd.sock root-dependency hypothesis is still
unconfirmed.** It remains true by reading the Jenkinsfile's own
committed comments (*"No sudo: the Jenkins container already runs as
root (documented tradeoff)... sudo isn't installed in the image"*,
targeting `ctr --address /run/k3s/containerd/containerd.sock` — that
socket is `srw-rw---- root:root` (mode 660), unreachable by the new
non-root `jenkins` user, real host UID 1000 under `--userns=keep-id`,
not in the `root` group) — but this run never reached that line, so
it's a documented risk carried forward, not something re-verified live
today. Per instruction, neither this buildx gap nor the containerd.sock
permissions were touched this session.

## 7. ADR-0001 addendum

Added, dated 2026-08-20: documents `--security-opt label=disable`
(used for the podman-socket mount) as a deliberate, scoped deviation
from the project's usual `:Z` labeling convention, and why — the socket
is a live file owned by another process (the host user's
`podman.socket` systemd unit), and `:Z`'s exclusive relabeling would
risk breaking the host session's own access to it. `:Z`/`:z` remain the
default for everything else.

## 8. Rollback state

`jenkins-old-root-rollback` left stopped, not removed. Volume backup at
`/home/user/jenkins_home_backups/jenkins_home_backup_20260819_222804.tar.gz`.
Deletion of either is a separate decision, not part of this task.

## 9. Follow-up session — buildx fix and re-run (2026-08-20)

Goal: fix the `docker-buildx` gap from item 1 below, then re-run the
pipeline for real to resolve the containerd.sock question from item 2
below (documented hypothesis vs. confirmed live result). Explicit scope
for this session: get a confirmed (a)/(b) result, do not attempt to fix
containerd.sock itself.

### 9.1 Package name correction: `docker-buildx-plugin` doesn't exist here

Before editing the Dockerfile, checked what package actually provides
buildx rather than assuming the name. `docker-buildx-plugin` is Docker's
*official apt repo* naming — this Dockerfile doesn't add that repo, it
uses Debian's own repos (same as the existing `docker.io`/`docker-cli`
install). `apt-cache policy docker-buildx-plugin` against the exact base
image returned nothing; `apt-cache search buildx` showed the real name
is **`docker-buildx`**. Same category of gap as the `docker.io` vs
`docker-cli` split found last session — checked instead of assumed.

### 9.2 Verified empirically: package install alone is sufficient, no `buildx create --use` needed

Built a throwaway test image (`docker.io/jenkins/jenkins:lts-jdk17` +
`docker.io` + `docker-cli` + `docker-buildx`, discarded after use) and
ran it as a disposable container with the same socket-mount pattern as
`run.sh`, against the real podman socket and the real `grc-access-ai`
repo (mounted read-only, same as the live setup). `docker build --load`
succeeded immediately — no `docker buildx create --use` step was
needed. Buildx auto-registers a default `docker-container` builder as
soon as the plugin is present, and that builder lazily bootstraps its
own BuildKit container (`buildx_buildkit_default`) on first invocation;
this worked against Podman's Docker-compat socket without issue.

This also matters structurally: even if a manual `create --use` step
*had* been needed, baking it into the Dockerfile via `RUN` would have
been a no-op in practice — buildx's builder config lives under
`$HOME/.docker/buildx`, i.e. `/var/jenkins_home/.docker/buildx` for the
`jenkins` user, and anything written there at image-build time is
shadowed by the `jenkins_home` named volume mount at container start
(same class of gotcha as the kubeconfig path fix from last session —
anything under `/var/jenkins_home` baked into the image is invisible at
runtime once the volume takes over).

The leftover `buildx_buildkit_default` container from this throwaway
test was removed (`podman rm -f`) before the real swap, so the real
pipeline run below would create its own from a clean state rather than
reuse test debris — a more representative "real first run."

`jenkins/Dockerfile` updated: added `docker-buildx` to the apt-get line,
with the package-name correction and the "install alone is sufficient"
finding documented inline.

### 9.3 Rebuild

```
podman build -t localhost/jenkins-agent:latest -t localhost/jenkins-agent:v2-buildx -f jenkins/Dockerfile jenkins/
```

Tagged both `:latest` (this project's no-registry convention) and
`:v2-buildx` so old and new images stay distinguishable on this host.
Build succeeded cleanly.

### 9.4 Container swap

Confirmed current state first rather than assuming: `jenkins-old-root-
rollback` (the original root-based container from before Wave 2) was
still stopped, untouched. The container actually running was `jenkins`
— the non-root swap from earlier this session, still on the
pre-buildx-fix image.

Stopped it and renamed it (kept, not removed, same rollback discipline
as before): `jenkins` → `jenkins-pre-buildx-rollback`. Started the new
container via `jenkins/run.sh` unchanged (same `--userns=keep-id` +
`--security-opt label=disable` + socket/kubeconfig/containerd-socket
mounts as before) — `run.sh` already pointed at
`localhost/jenkins-agent:latest`, which now resolves to the freshly
built buildx-enabled image.

### 9.5 Verification

```
podman exec jenkins whoami            → jenkins (not root)
podman exec jenkins id                → uid=1000(jenkins) gid=1000(jenkins) groups=1000(jenkins)
podman exec jenkins docker version    → succeeds against the mounted Podman socket
podman exec jenkins docker buildx version → github.com/docker/buildx 0.13.1+ds1
podman exec jenkins docker buildx ls  → default* docker-container builder present
podman logs jenkins                   → "Loaded all jobs" / "Jenkins is fully up and running"
```

All passed — ownership fix from earlier in the session still holds
after this second swap.

### 9.6 Pipeline re-run

Job path re-confirmed via `GET /api/json` rather than assumed unchanged
— resolved to the same `/job/grc-access-ai`, no folder nesting.
Triggered via `POST /job/grc-access-ai/build` with the admin API token
read directly from `~/.jenkins_token_tmp2` inside a single non-echoing
shell command and never assigned to a persistent env var, printed, or
logged — same discipline as last time.

**Build #12, result: FAILURE, duration ~31s** (vs. ~8s for build #11 —
got substantially further this time).

- **Lint / Test: passed cleanly**, same as build #11, no change.
- **Build: `docker build --load` succeeded in full this time.**
  BuildKit booted (`buildx_buildkit_default` container created fresh),
  resolved `python:3.12-slim`, built all layers, exported to the local
  Docker image store. The buildx fix from 9.1/9.2 is confirmed working
  end-to-end in the real pipeline, not just the throwaway test.
- **Build then failed one step later, exactly where originally
  predicted:**
  ```
  + docker save grc-access-ai:12
  + ctr --address /run/k3s/containerd/containerd.sock -n k8s.io images import -
  ctr: failed to dial "/run/k3s/containerd/containerd.sock": connection
  error: desc = "transport: error while dialing: dial unix
  /run/k3s/containerd/containerd.sock: connect: permission denied"
  ```
  Confirmed live: `/run/k3s/containerd/containerd.sock` is
  `srw-rw---- root:root` (mode 660) on the host. The `jenkins` container
  runs as uid=1000(jenkins)/gid=1000(jenkins) under `--userns=keep-id`,
  not in the `root` group and not mapped to it — permission denied is
  the expected, correct outcome of that mismatch, not a misconfiguration
  of this run.
- Deploy approval / Deploy stages skipped (build failed first), same as
  before.

**Result: outcome (b).** The containerd.sock root-dependency claim in
the Jenkinsfile's own comments is confirmed accurate and reproducible
against a live run, not just a documented-but-untested hypothesis. This
is a real, standing architectural conflict between the Wave 2 non-root
Jenkins goal and the Build stage's root-only containerd socket access —
now an actual open decision (grant the `jenkins` user group access to
the socket somehow, run the import step differently, or accept a
scoped root exception for this one command) rather than a hypothesis
carried forward undemonstrated. Per instruction, not attempted or
decided in this session — flagging for the next one.

## 10. NetworkPolicy hardening — Keycloak (2026-08-20)

Goal: scope Keycloak's metrics port (9000) and auth port (8443) to their
actual consumers instead of leaving them open cluster-wide, per the Wave
2 scope doc now that ingress is stable. Decision on scope width made
with the user up front: **scoped to the Keycloak pod only**, not a
namespace-wide default-deny — Postgres, Grafana, and the
keycloak-operator pod are deliberately untouched this wave. A
namespace-wide default-deny is real follow-up work but needs every
legitimate egress path enumerated first (DNS, external hosts, etc.),
not folded into this pass. Filed as a Wave 3 candidate below.

### 10.1 Selectors — confirmed live, not assumed

- **Keycloak pod**: `app=keycloak, app.kubernetes.io/instance=keycloak-
  rehearsal, app.kubernetes.io/managed-by=keycloak-operator` — matches
  `kubectl get keycloaks... -o yaml`'s `status.selector` exactly.
- **Prometheus pod**: `app=prometheus`, same `keycloak` namespace as
  Keycloak (confirmed via `kubectl get pods -n keycloak --show-labels`)
  — no `namespaceSelector` needed for the management-port rule.
- **Postgres pod**: `app=postgres`, same namespace.
- **Grafana pod**: `app=grafana`, same namespace (not touched by any
  policy this wave, noted for completeness since it was asked to be
  confirmed).
- **Traefik**: `app.kubernetes.io/name=traefik,
  app.kubernetes.io/instance=traefik-kube-system`, namespace
  `kube-system` — read directly from
  `kubectl get deploy traefik -n kube-system -o
  jsonpath='{.spec.selector.matchLabels}'`, not the Helm chart docs.
- All namespaces here already carry the standard auto-label
  `kubernetes.io/metadata.name=<name>` (confirmed via `kubectl get ns
  --show-labels`, k3s v1.36), so cross-namespace `namespaceSelector`s
  could target namespaces reliably without adding custom labels.

### 10.2 A real gotcha found before writing anything: the operator owns its own NetworkPolicy

`kubectl get networkpolicy -n keycloak` showed an existing
`keycloak-rehearsal-network-policy`, owned by the `Keycloak` CR
(`ownerReferences` + a `javaoperatorsdk.io/previous` annotation — both
markers of a JOSDK-managed dependent resource). It already existed and
was already permissive: `https` (8443) and `management` (9000) both had
bare `ports:` entries with **no `from:`** at all — open to any source in
the cluster. Hand-editing that resource directly would have been
reverted on the operator's next reconcile.

Checked the CRD instead of working around it: `kubectl explain
keycloaks.spec.networkPolicy` revealed a real, documented customization
point — `enabled`/`http`/`https`/`management`, each accepting a list of
`NetworkPolicyPeer`-shaped sources (ipBlock/namespaceSelector/
podSelector), with the CRD's own description confirming empty-or-missing
means "matches all sources." `k8s/keycloak/keycloak-cr.yaml` updated to
set `https` to the Traefik selector and `management` to the Prometheus
selector. Applied via `kubectl apply -f k8s/keycloak/keycloak-cr.yaml`
and confirmed the operator regenerated its NetworkPolicy with the new
`from:` blocks within seconds — no fighting the reconciler.

The CRD's `networkPolicy` schema only covers Ingress — no Egress
equivalent. Keycloak's own egress (to Postgres, and to cluster DNS to
resolve Postgres's Service DNS name) is default-denied via a **separate,
hand-written, Egress-only** `k8s/keycloak/network-policy.yaml`, so it
composes with the operator's Ingress-only policy instead of colliding
with it (NetworkPolicies selecting the same pod are additive per
`policyType`, not merged/replaced — confirmed this is safe by policyType
rather than assuming).

### 10.3 Applied and tested

```
kubectl apply -f k8s/keycloak/keycloak-cr.yaml
kubectl apply -f k8s/keycloak/network-policy.yaml
```

**Positive — Prometheus scrape (port 9000):**
`kubectl exec deploy/prometheus -- wget -qO- localhost:9090/api/v1/targets`
→ `keycloak -> up`. Unaffected by the new scoping.

**Positive — Traefik reach (port 8443), via the real ingress path:**
`curl -sk https://localhost/realms/master/.well-known/openid-configuration
-H "Host: localhost"` → `HTTP 500`, but the TLS handshake completed and
Traefik returned its own "Internal Server Error" body — i.e. the
connection was **not** blocked at the network layer; it reached the app
layer and failed there. Cross-checked `kubectl logs -n kube-system
deploy/traefik`: the identical `tls: failed to verify certificate:
x509: certificate is valid for 127.0.0.1, not 10.42.0.2` error is
present in log lines timestamped **2026-08-18**, two days before this
session touched anything — a pre-existing Traefik-to-Keycloak backend
TLS SAN mismatch, unrelated to and not caused by this NetworkPolicy
work. Flagging it here since it's a real, live issue, but out of scope
to fix in this pass.

**Negative — unrelated pod blocked:** a throwaway pod in the `default`
namespace (`curlimages/curl`, no matching labels) attempting both
`:9000/health` and `:8443/...` directly against
`keycloak-rehearsal-service` got `HTTP 000` (connection refused/timeout)
on both — confirmed the default-deny-then-allow behavior is real, not
just applied-and-assumed. k3s's bundled network-policy controller is
enforcing (no `--disable-network-policy` flag on this host's `k3s.service`,
confirmed by reading the unit file).

### 10.4 kc-toolbox side effect — investigated and resolved, not an open gap

`k8s/README.md`'s documented in-cluster admin-scripting pattern
(`kc-toolbox` pod hitting `keycloak-rehearsal-service` directly on 8443)
predates this policy and has **no labels at all**
(`kubectl get pod kc-toolbox --show-labels` → `<none>`) — it does not
match either the Traefik or Prometheus selector, so it would now be
blocked the same way the negative test above was.

Checked whether this is a real regression before deciding whether to add
a third allowed source: `kc-toolbox` was a debugging tool built during
Wave 1's SAML/TOTP troubleshooting, not an ongoing operational
component — its access path was never intentionally exposed long-term,
it simply hadn't been revisited since. The pod is `Completed`, not
running, and Wave 1 history confirms it was last relevant during that
debugging window with no legitimate use since (see `k8s/README.md`'s
own "Reproducing this from scratch" — provisioning today runs through
`kc_provision.py`/`kc_config.py` directly, not through re-running
`kc-toolbox` as a standing admin channel).

**No allow-rule added.** This is a hardening pass correctly catching a
stale access path as a side effect, not an unresolved gap needing a
decision — closing it out rather than carrying it forward.

## 11. Postgres image tag pinned to confirmed running version (2026-08-20)

Goal: replace the floating `postgres:16` tag with an exact version tag,
per the confirmed decision (version tag, not digest). The requirement
that mattered most here: pin to whatever's actually running, not
whatever "latest 16.x" happens to be today — those are not guaranteed
to be the same image.

### 11.1 Confirmed running version — and a real gotcha in how

Old tag in `k8s/postgres/statefulset.yaml`: `docker.io/library/postgres:16`.

`kubectl exec postgres-0 -- postgres --version` →
`postgres (PostgreSQL) 16.15 (Debian 16.15-1.pgdg13+2)`. Straightforward
so far — but pinning the manifest to `postgres:16.15` and calling it done
would have skipped the actual point of this task: confirming that tag,
*today*, still resolves to the same image already running.

It doesn't, at the top level. `docker-content-digest` for `postgres:16.15`
on Docker Hub right now is `sha256:e17e860...`; the running pod's cached
image digest is `sha256:11a9d238...` — different multi-arch index
digests. Chased this down instead of either (a) assuming they matched
because the version string matched, or (b) assuming they were
meaningfully different and giving up on tag-pinning in favor of digest
pinning (already ruled out by the confirmed decision):

- Pulled the running image's own embedded OCI annotations directly from
  local containerd (`ctr content get` on the index digest, no registry
  round-trip needed): `org.opencontainers.image.version: "16.15"`,
  built `2026-08-13T19:15:55Z`, from `docker-library/postgres` git
  revision `9d15534...`, based on `debian:trixie-slim`. The amd64/linux
  platform-manifest digest embedded in that index:
  `sha256:56f243d2...`.
- Queried the registry (Docker Hub's v2 API, anonymous pull token) for
  what `postgres:16.15` resolves to *today* for amd64/linux specifically
  (not just the top-level index digest): **`sha256:56f243d2...`** — the
  exact same platform-manifest digest as what's already running.
- Conclusion: the index-level digest drift is from something else
  changing in the multi-arch manifest list (most likely an
  attestation-manifest re-sign, which Docker's official-images pipeline
  does independently of the actual image content) — not a rebuild of
  the amd64 image itself. The bytes this node actually runs are
  unchanged.

### 11.2 Applied and verified at the deepest level available, not assumed from the reasoning above

`k8s/postgres/statefulset.yaml` updated to `docker.io/library/postgres:16.15`
(comment added explaining the above, so the next person doesn't have to
redo this investigation). Applied via `kubectl apply`.

A pod recreation **did** happen — new pod UID, `restartCount: 0`, new
`startTime` — because the image string in the StatefulSet's pod
template changed, which K8s always treats as a spec change regardless
of whether the underlying content differs. That part wasn't avoidable
by any tag choice, only digest-pinning could have avoided it, and that
was already off the table by the confirmed decision.

Verified the *content* didn't change, at the most authoritative layer
available — the actual running container's resolved image reference,
not kubelet's summary status fields (which lagged/showed stale values
briefly): `crictl ps -o json` on the node showed the running
`postgres-0` container's `imageRef` as
`sha256:19d88319be...` (an OCI image *config* digest). Cross-checked
this against the amd64 platform manifest's own `config.digest` field
(`ctr content get sha256:56f243d2...`) — **exact match.** This is as
close to "prove the bytes are identical" as available without a full
layer-by-layer diff: same config digest means same image config (env,
entrypoint, layers list) end to end.

`postgres --version` post-recreation: unchanged,
`PostgreSQL 16.15 (Debian 16.15-1.pgdg13+2)`.

### 11.3 Data and app-level connectivity, tested live

- `pg_isready` → accepting connections immediately.
- `SELECT count(*) FROM realm;` → `2` (PVC-backed data survived the pod
  recreation, as expected for a StatefulSet — same volume, new pod).
- Keycloak's logs showed a real but brief and expected blip right at
  the moment of the swap: `UnknownHostException:
  postgres.keycloak.svc.cluster.local` at `16:57:30`–`16:57:40` (the
  ~10-second window while the old pod was terminating and the new one's
  endpoint/DNS hadn't caught up yet, normal for a headless-Service
  StatefulSet restart). No further DB errors in the logs after that.
- Confirmed real recovery with a live functional test, not just "no
  more errors in the log": Keycloak's own realm-config endpoint
  requires a live DB read to answer. Testing it through Traefik hit the
  pre-existing, unrelated TLS SAN issue (§10.3) and returned a
  content-free `500` — not useful as a DB-connectivity test. Bypassed
  Traefik with a direct `kubectl port-forward` to
  `keycloak-rehearsal-service:8443` instead:
  `GET /realms/master/.well-known/openid-configuration` →
  `HTTP 200` with a real issuer URL in the response body. End-to-end
  proof Keycloak is querying the freshly-recreated Postgres
  successfully right now, not just that the pod looks healthy.

### 11.4 Result

**No-op version-wise, as intended.** Old floating tag `postgres:16` →
confirmed running `PostgreSQL 16.15` (Debian 16.15-1.pgdg13+2, built
2026-08-13) → new pinned tag `postgres:16.15`, verified via config-digest
match to be the exact same image content, not just the same
version-number string. One pod recreation happened (StatefulSet
mechanics, unavoidable for any tag change from a floating tag) — zero
data loss (PVC-backed), one brief (~10s) expected connection blip that
self-recovered, confirmed via a live functional query afterward.

**grc-access-ai**: checked, doesn't apply. It uses SQLite via a
PVC-holder StatefulSet (`k8s/db/statefulset.yaml`, `busybox` holding the
mount open) — no Postgres image anywhere in that repo. Logged as
confirmed-N/A in that repo's own Wave 2 build log rather than silently
skipped.

## Open items for next session

1. ~~Add `docker-buildx-plugin` to `jenkins/Dockerfile`~~ — done this
   session (9.1–9.3); correct package name was `docker-buildx`, not
   `docker-buildx-plugin`, and no `buildx create --use` step was
   needed. `docker build --load` is confirmed working end-to-end.
2. **Confirmed open, no longer just a hypothesis:** reconcile the
   non-root Jenkins goal with the Build stage's root-dependent
   `/run/k3s/containerd/containerd.sock` access (mode 660, root:root).
   Build #12 reproduced this live: `ctr images import` fails with
   `permission denied` as the non-root `jenkins` user. Needs an actual
   decision next session — options include adding a group-access path
   to the socket, moving the import step to a context that has it, or
   a scoped/documented root exception for just this command — not
   attempted this session per scope.
3. New from this session: two more rollback containers now exist
   alongside the volume backup — `jenkins-old-root-rollback` (original
   root-based container, pre-Wave-2) and `jenkins-pre-buildx-rollback`
   (non-root but pre-buildx-fix, from earlier this session). Both left
   stopped, not removed. Pruning any of these is a separate decision,
   not part of this task.
4. **Open, dated backlog item — pre-existing Traefik→Keycloak backend
   TLS SAN mismatch** (`certificate is valid for 127.0.0.1, not
   10.42.0.2`), found in Traefik's own logs dated 2026-08-18, unrelated
   to and not caused by this session's NetworkPolicy work but still
   blocking real traffic through the ingress path with a `500`. Logged
   here and in `k8s/README.md`'s "Known gaps carried forward" section
   (so it doesn't quietly disappear before it resurfaces during a
   recording session) — needs a real fix (reissue the cert with a SAN
   Traefik can validate, or terminate TLS differently at Traefik)
   rather than continuing to work around it.
5. ~~`kc-toolbox`'s documented direct-access path to Keycloak no longer
   works under the new NetworkPolicy~~ — investigated and resolved
   (§10.4): confirmed a stale Wave-1-era debugging tool with no
   ongoing legitimate use, not a regression. No allow-rule added,
   closed out rather than carried forward.
6. Namespace-wide default-deny (`keycloak` and `grc-p1`) was explicitly
   deferred this session as a scope decision, not an oversight — it
   needs every legitimate egress path enumerated first: DNS, the
   external Podman-Keycloak host (192.168.1.178), AWS Bedrock/SNS
   egress from `grc-p1`, and in-namespace scrape/service traffic for
   Prometheus, Grafana, cert-db, and pushgateway on both sides. Real
   Wave 3 candidate, not a quick follow-up.
