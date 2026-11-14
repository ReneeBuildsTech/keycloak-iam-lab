# Wave 2 (observability-and-hardening) — Jenkins container swap

Date: 2026-08-19 / 2026-08-20
Goal: swap the `jenkins` container from a root-based setup to a
non-root, least-privilege one built from `jenkins/Dockerfile`, without
losing existing Jenkins state (jobs, credentials, identity).

## 1. Pre-swap audit of `jenkins_home`

Container was already stopped (`Exited (143)`, 2 days idle) rather than
running, so the audit ran directly against the named volume
(`jenkins_home`, mountpoint
`/home/$USER/.local/share/containers/storage/volumes/jenkins_home/_data`)
instead of `podman exec`.

Finding: ownership was split across two real host UIDs —

- **6,121 paths** owned by host UID 1000 ($USER) — written after the
  container had been switched to `--user root` (root-in-rootless-podman
  maps to the real invoking host UID under the *default*, non-keep-id
  namespace).
- **3,502 paths** (later corrected to **3,502**, see below) owned by
  host UID 525287 — `/etc/subuid`'s slot for container UID 1000
  (`$USER:524288:65536` → UID 1000 lands at 524288+999). These were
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
`/home/$USER/jenkins_home_backups/jenkins_home_backup_20260819_222804.tar.gz`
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
1000, `secrets/` readable directly as `$USER`, entry count still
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

## 6. grc-access-ai pipeline end-to-end run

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
`/home/$USER/jenkins_home_backups/jenkins_home_backup_20260819_222804.tar.gz`.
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

## 12. Scoped read-only Postgres role for Grafana (2026-08-20)

Goal: stop Grafana's SQL datasource from authenticating as the same
shared credential Keycloak itself uses, and replace it with a role
scoped to exactly what the dashboard panels query.

### 12.1 Confirmed current auth — worse than "shared," actually superuser

Checked rather than assumed: the live `grafana-datasources` Secret's
Postgres block used `user: keycloak` — literally the same username as
`postgres-credentials`' `POSTGRES_USER`, the role Keycloak itself
connects as. Checked what that role can actually do, not just its name:

```
SELECT rolname, rolsuper, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname='keycloak';
 rolname  | rolsuper | rolcreaterole | rolcreatedb
----------+----------+---------------+-------------
 keycloak | t        | t             | t
```

Full superuser, `CREATEROLE`, `CREATEDB` — the default bootstrap
privilege set the official `postgres` image grants to whatever
`POSTGRES_USER` names. Grafana had been holding a credential that could
drop the entire database, not just over-broad read access.

### 12.2 Exact tables — read from the real panel queries, not guessed

`k8s/grafana/dashboard.json` has 3 panels total; only 2 use the Postgres
datasource (the third, Auth Failures, is Prometheus-only):

| Panel | Table(s) queried |
|---|---|
| TOTP Enrollment Progress | `public.user_entity`, `public.credential` |
| Admin Actions (recent) | `public.admin_event_entity` |

All three tables confirmed to live in the `public` schema of the
`keycloak` database (`\dt`), owned by the `keycloak` role.

### 12.3 New role — exact grants

```sql
CREATE ROLE grafana_readonly WITH LOGIN PASSWORD '<generated, 30 chars>';
GRANT CONNECT ON DATABASE keycloak TO grafana_readonly;
GRANT USAGE ON SCHEMA public TO grafana_readonly;
GRANT SELECT ON public.user_entity, public.credential, public.admin_event_entity TO grafana_readonly;
```

Deliberately **not** `GRANT SELECT ON ALL TABLES IN SCHEMA public` and
**not** `ALTER DEFAULT PRIVILEGES` — scoped to exactly the 3 tables
today's panels use, per the task's instruction not to grant blanket read
unless the panels genuinely span everything (they don't). Committed as
`k8s/postgres/grafana-readonly-role.sql` for reproducibility, with a
`REPLACE_WITH_PG_GRAFANA_PASSWORD` placeholder matching this repo's
existing convention (`k8s/grafana/datasources.yaml.example`).

Confirmed the role itself, not just the grants: `rolsuper=f,
rolcreaterole=f, rolcreatedb=f, rolcanlogin=t` — no privileges beyond
what was explicitly granted.

### 12.4 Applied — Secret updated, Grafana restarted

`grafana-datasources` Secret's Postgres block updated: `user:
grafana_readonly`, new password. Grafana only reads its provisioning
files at startup, so `kubectl rollout restart deployment grafana` was
needed for the new credential to take effect (same reasoning as the
oauth2-proxy restart in §NetworkPolicy work — an already-running pod
doesn't pick up a changed mounted Secret's meaning on its own).

Templates updated for future reproducibility, not just the live
cluster: `k8s/grafana/datasources.yaml.example` (`user`/`password`
placeholders renamed to `REPLACE_WITH_PG_GRAFANA_USER`/`_PASSWORD`),
`k8s/secrets.env.example` (new `PG_GRAFANA_USER`/`PG_GRAFANA_PASSWORD`
pair), and `k8s/README.md`'s reproduction steps (new role-creation
command inserted before the datasource Secret is applied).

**Found while touching this, not fixed (out of scope for today):** the
existing "fill in PG_* first" `envsubst` step in `k8s/README.md` doesn't
actually work — `datasources.yaml.example`'s `REPLACE_WITH_*`
placeholders are plain text, not `$VAR`/`${VAR}` syntax, so `envsubst`
silently leaves them untouched. Predates this change. Flagged inline in
the README rather than fixed, since fixing the substitution mechanism
project-wide is a separate, slightly bigger decision (touches the
existing `PG_USER`/`PG_PASSWORD`/`PG_DB` placeholders too) than this
task's scope. The new role-creation step added this session uses a
working `sed` substitution instead, so at least that part is genuinely
reproducible as written.

### 12.5 Tested — positive and negative, both through real connections

**Positive, direct (before touching Grafana):** connected as
`grafana_readonly` over TCP (`psql -h localhost`, matching how Grafana
actually connects — not a local trust-auth shortcut) and ran both
panels' exact `rawSql` queries. Both returned real data matching what
the shared-credential connection returned earlier (TOTP: `0.0`; Admin
Actions: real rows).

**Positive, end-to-end through Grafana itself (the test that actually
matters):**
- `GET /api/datasources` → confirmed the live datasource's `user` field
  now reads `grafana_readonly`.
- `GET /api/datasources/uid/.../health` → `{"status":"OK","message":
  "Database Connection OK"}` (one earlier attempt returned "Unable to
  load datasource metadata" — the pod was still warming up seconds
  after the rollout restart; retried and it was consistently healthy
  afterward, not a real failure).
- `POST /api/ds/query` with each panel's exact `rawSql`, through
  Grafana's own query API (not a direct DB connection) — both returned
  `status: 200` with real data: TOTP panel's `pct_enrolled: 0`, Admin
  Actions panel's 19 rows with the expected fields. This is the actual
  rendering path Grafana's dashboard UI uses, not a proxy for it.

**Negative — proved restriction, not just declared it, connected as
`grafana_readonly` directly:**
```
UPDATE user_entity SET username = 'pwned' WHERE username = 'admin';
→ ERROR: permission denied for table user_entity

SELECT * FROM realm LIMIT 1;
→ ERROR: permission denied for table realm

CREATE TABLE grafana_readonly_test (id int);
→ ERROR: permission denied for schema public
```
All three rejected: a write attempt on an in-scope (granted) table, a
read attempt on an out-of-scope table, and a DDL attempt requiring
schema-level CREATE. `grafana_readonly` genuinely can only `SELECT` on
its 3 granted tables — confirmed, not assumed from the `GRANT` syntax
alone.

### 12.6 Old credential — described, not logged literally

Old: `keycloak` role, the same superuser credential Keycloak's own DB
connection uses (`postgres-credentials` Secret's `POSTGRES_USER`/
`POSTGRES_PASSWORD`). Still in place and still used by Keycloak itself
— out of scope to *restrict*, since Keycloak genuinely needs that level
of access to its own schema (migrations, etc.). Only Grafana's *use* of
it was replaced with the new scoped role above. Its password was
rotated separately — see §12.7 below — as a precaution, not a scope
change.

**Self-reported handling lapse:** while reading the live
`grafana-datasources` Secret to preserve its Prometheus block unchanged
(so only the Postgres block needed editing), the command's output
included the *old* plaintext password inline
(`kubectl get secret ... -o jsonpath='...' | base64 -d`, which dumps the
whole `datasources.yaml` including `secureJsonData.password`). That
value appeared in this session's tool output. In hindsight the
Prometheus block should have been reconstructed from the committed
template instead of read from the live Secret, avoiding the need to
view the Postgres block at all. The value was not written to any file,
log, or commit — but it did transit this session's transcript.

### 12.7 Password rotation — the exposed credential, actually rotated (2026-08-20)

Why: the `keycloak` role's password (§12.6) transited this session's
tool output while inspecting the live Secret. Rotated as a precaution,
independent of the scoped-role work above.

**Checked who else authenticates as this role before assuming it was
just Keycloak** — grepped every manifest referencing
`postgres-credentials` or `PG_USER`/`PG_PASSWORD` directly:
- `k8s/keycloak/keycloak-cr.yaml` — Keycloak's own DB connection. Live,
  running, needed a restart.
- `k8s/keycloak/toolbox-pod.yaml` — also wires `PG_USER`/`PG_PASSWORD`
  from this Secret (used by `scripts/kc_db_ingest.py`). Currently
  `Completed`, not running (same stale Wave-1 tool identified in
  §10.4) — no live pod to restart. Would pick up the new password
  automatically if ever recreated, since it reads from the Secret at
  pod start.
- `k8s/postgres/statefulset.yaml` — sets `POSTGRES_USER`/
  `POSTGRES_PASSWORD` on the Postgres container itself, but **this is
  bootstrap-only.** The official `postgres` image only applies those
  env vars on first-ever `initdb` against an empty data directory —
  changing the Secret and restarting the already-initialized Postgres
  pod would **not** actually change the role's real password in the
  database, it would just make the Secret's value stop matching
  reality. Confirmed this rather than assuming a Secret-update +
  restart would be sufficient, which is why the actual rotation
  mechanism below uses `ALTER ROLE`, not a Postgres pod restart.

**Rotation, in order:**
1. Generated a new 32-character password.
2. `ALTER ROLE keycloak WITH PASSWORD '<new>';` run directly against
   live Postgres (`psql -U keycloak`, local socket, no restart) — this
   is the actual mechanism that changes what the database accepts.
3. `postgres-credentials` Secret updated to match, via
   `kubectl create secret ... --dry-run=client -o yaml | kubectl apply
   -f -` (reads only the non-secret `POSTGRES_USER`/`POSTGRES_DB`
   fields from the live Secret to preserve them, never the password —
   deliberately avoiding the exact mistake from §12.6).
4. `kubectl rollout restart statefulset keycloak-rehearsal` — the only
   live consumer. New pod: new UID, `restartCount: 0`,
   `startTime: 2026-08-20T17:39:15Z`.

**Verified live, same method as the Postgres image-pin work (§11.3),
not just "pod is Running":** direct `kubectl port-forward` to
`keycloak-rehearsal-service:8443` (bypassing the unrelated pre-existing
Traefik TLS SAN issue, §10.3), `GET
/realms/master/.well-known/openid-configuration` → `HTTP 200` with a
real issuer URL. Cross-checked Keycloak's own logs post-restart for any
`error`/`exception`/`password`/`authentication` lines — none. Real
proof Keycloak is querying Postgres successfully with the rotated
password, not an assumption from pod readiness alone.

`grafana_readonly` (§12.3) is a separate role with its own independent
password — unaffected by this rotation, not re-tested.

### 12.8 README `envsubst` fix — the bug found in §12.4, actually fixed

§12.4 found that `k8s/README.md`'s documented `envsubst` step never
worked, because `k8s/grafana/datasources.yaml.example`'s
`REPLACE_WITH_*` placeholders were plain text, not `$VAR`/`${VAR}`
syntax — `envsubst` silently left them untouched. Small and adjacent to
work already being done in this file, so fixed now rather than left for
someone else to trip over:

- `k8s/grafana/datasources.yaml.example`: `REPLACE_WITH_PG_DB` →
  `${PG_DB}`, `REPLACE_WITH_PG_GRAFANA_USER` → `${PG_GRAFANA_USER}`,
  `REPLACE_WITH_PG_GRAFANA_PASSWORD` → `${PG_GRAFANA_PASSWORD}`.
- `k8s/postgres/grafana-readonly-role.sql` (new this session, §12.3):
  same fix applied at birth — `${PG_GRAFANA_PASSWORD}` from the start,
  rather than introducing the same bug in a brand-new file.
- `k8s/README.md`: both reproduction steps now use a single, consistent
  `envsubst` call each (the role-creation step's earlier `sed`
  workaround from this session removed, no longer needed).

**Verified, not assumed fixed:** ran `envsubst` against both files with
fake env vars set (`PG_DB=testdb PG_GRAFANA_USER=testuser
PG_GRAFANA_PASSWORD=testpass`) and confirmed real substitution in the
output (`database: testdb`, `CREATE ROLE grafana_readonly WITH LOGIN
PASSWORD 'testpass';`) — not just that the placeholder syntax looks
right.

Scope note: only the `PG_GRAFANA_*` and `PG_DB` placeholders needed
fixing for this task's files. `k8s/secrets.env.example`'s original
`PG_USER`/`PG_PASSWORD` were never placeholders in a templated
file in the first place (they're consumed via `--from-literal` in
direct `kubectl create secret` commands, not `envsubst`), so nothing
there needed the same fix.

## 13. Alertmanager routing via SNS (2026-08-20)

Goal: infra-level alerting (pod crash-loops, Bedrock error spikes,
job failures) for both keycloak-iam-lab and grc-access-ai, routed
through Alertmanager to SNS, reusing grc-access-ai's existing SNS
integration pattern. Investigated before building anything, per
instruction — findings below shaped several decisions.

### 13.1 Investigation: grc-access-ai's actual SNS pattern

Checked rather than assumed:
- **Auth**: `certifier/cert_engine.py`'s `boto3.client('sns',
  region_name=os.getenv('AWS_REGION'))` — no explicit credentials in
  code, relies on boto3's default credential chain. The actual
  credentials come from a plain K8s Secret (`grc-aws-credentials`:
  `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`/`AWS_REGION`), injected
  via `envFrom.secretRef` into both `dashboard/deployment.yaml` and
  `certifier/job.yaml`. Explicitly documented in that repo's
  `k8s/secrets.env.example` as a deliberate choice: no IRSA/Pod
  Identity available on this single-node, non-EKS cluster.
- **Existing topic**: `arn:aws:sns:us-east-1:<account-id>:okta-siem-alerts`
  — turned out to be a pre-existing, shared, cross-project topic (name
  indicates it originated from a separate Okta/SIEM project), not
  created fresh for grc-access-ai. One confirmed email subscription
  (`[redacted]`), default AWS-managed resource policy
  (same-account principals). Confirmed via `aws sts get-caller-identity`
  (account `<account-id>`) and `aws sns get-topic-attributes`/
  `list-subscriptions-by-topic` — read-only AWS CLI calls only; broader
  IAM enumeration (`iam:ListUsers`) was blocked by the environment's
  safety classifier, and wasn't needed anyway since the *pattern*
  (mechanism), not the exact policy JSON, was what needed replicating.
- **Message pattern**: `sns.publish(TopicArn=..., Subject='[grc-access-ai] ...',
  Message='...')` — simple Subject/Message publish, bracketed
  project-tag prefix. Mirrored in Alertmanager's own `sns_configs`
  Subject template below.

### 13.2 Investigation: Alertmanager/PrometheusRule status

Confirmed absent everywhere before building anything: `kubectl get crd`
showed no `PrometheusRule`/`Alertmanager` CRDs installed in this
cluster at all — no Prometheus Operator. Both existing Prometheus
instances (this repo's and grc-access-ai's) are hand-rolled
Deployments with a static ConfigMap and no `alerting:` block. A literal
`PrometheusRule` CRD would be inert without the Operator's reconciler
watching it.

### 13.3 Architecture decisions, confirmed with the user before building

Three real forks, each resolved before writing manifests:

1. **Rule format: plain Prometheus rule files, not PrometheusRule
   CRDs.** Installing the Operator would mean migrating both existing
   hand-rolled Prometheus Deployments to Operator-managed CRs — a real
   Wave 1 architecture change, not just an addition — on a node already
   at 66% memory utilization (`kubectl describe node` at the time).
   Functionally identical alerting behavior either way.
2. **New dedicated SNS topic, not the shared `okta-siem-alerts` one.**
   Created `arn:aws:sns:us-east-1:<account-id>:wave2-infra-alerts` via
   `aws sns create-topic`, subscribed `[redacted]` via `aws
   sns subscribe` (pending confirmation until the user clicked the
   email link — confirmed done before the live test in §13.6).
3. **Single shared Alertmanager instance** (this repo's `keycloak`
   namespace), not one per namespace — both Prometheus instances point
   `alerting.alertmanagers` at it cross-namespace. Matches "one
   consistent alerting path" literally and avoids a second redundant
   pod on the memory-constrained node.

### 13.4 AWS credential for Alertmanager — handled as a real, separate credential-handoff step

Alertmanager needs its own AWS credential to actually call
`sns:Publish`. Given a read-only IAM call had already been blocked by
the safety classifier, and this is real AWS account state (not a lab
sandbox), asked the user rather than attempting to create IAM
credentials autonomously. User created a new IAM user scoped to
`sns:Publish` on just `wave2-infra-alerts` and provided the key pair via
a temp file on the host (`~/.alertmanager_aws_creds_tmp`, same handoff
pattern as the Jenkins API token earlier in Wave 2) — read directly into
`kubectl create secret generic alertmanager-aws-credentials`, never
echoed/logged, file deleted immediately after creation. `secrets.env.example`
updated with the placeholder pattern for reproducibility.

### 13.5 Built

- **`k8s/kube-state-metrics/deployment.yaml`** (new, shared, cluster-wide):
  needed because neither Prometheus instance had any source for pod/job
  *status* metrics (`kube_pod_container_status_waiting_reason`,
  `kube_job_status_failed`) — both only scrape their own app's
  `/metrics`, which is application metrics, not Kubernetes object
  status. Scoped RBAC to just `pods`/`jobs` `list`/`watch` (not
  kube-state-metrics' full default resource set) via `--resources=pods,jobs`,
  consistent with this project's least-privilege pattern elsewhere.
  Verified live: `kube_job_status_failed` and
  `kube_pod_container_status_waiting_reason` both present at
  `kube-state-metrics.keycloak.svc.cluster.local:8080/metrics` after
  deploy, not just assumed from the image's docs.
- **`k8s/prometheus/rules-configmap.yaml`**: `PodCrashLooping`
  (`kube_pod_container_status_waiting_reason{reason="CrashLoopBackOff"}
  == 1` for 2m). grc-access-ai's equivalent file adds `JobFailed` and
  `BedrockErrorSpike` (grc-access-ai-specific, see that repo's build log).
- **`k8s/prometheus/configmap.yaml`**: added `rule_files`, `alerting.
  alertmanagers` (pointed at the shared instance), and a new
  `kube-state-metrics` scrape job with `metric_relabel_configs` keeping
  only `namespace="keycloak"` series — both Prometheus instances scrape
  the same cluster-wide kube-state-metrics but each only keeps its own
  namespace's data, so `PodCrashLooping` only ever evaluates against
  its own pods even though the underlying exporter is cluster-wide.
  Verified live via PromQL (`kube_job_status_failed` returned zero rows
  here vs `["grc-p1"]` only on the other side, confirmed via direct
  query in §13.7-adjacent testing, not assumed from the relabel config
  text).
- **`k8s/alertmanager/`** (new): `configmap.yaml` (`sns_configs`
  receiver, `sigv4.region` set but `access_key`/`secret_key` deliberately
  omitted so the AWS SDK's default credential chain picks up the env
  vars from `alertmanager-aws-credentials` — same mechanism
  grc-access-ai's own boto3 client already relies on), `deployment.yaml`
  (`docker.io/prom/alertmanager:v0.28.1`, pinned to a real current
  version like the rest of this project's images), `network-policy.yaml`
  (scoped to just the Alertmanager pod — ingress from both Prometheus
  pods on 9093, egress to AWS on 443 + cluster DNS — same "named pods,
  not namespace-wide" pattern as the earlier Wave 2 NetworkPolicy work,
  since this pod now holds a real AWS credential).

Applied and verified before moving to the live test: Alertmanager's own
`/api/v2/status` showed the SNS receiver config loaded correctly
(topic ARN, region, Subject/Message templates all as written — not just
"pod is Running"), and both Prometheus instances' `/api/v1/alertmanagers`
showed the shared instance as an active target, confirming the
NetworkPolicy's cross-namespace ingress rule actually works for
grc-p1's Prometheus, not just in theory.

### 13.6 A separate, real bug found and fixed along the way: RollingUpdate deadlock

Hit this live rolling out the `configmap.yaml` change above — worth
documenting on its own, since it's unrelated to alerting specifically
and would have bitten any future config/image change to either
Prometheus Deployment.

**Symptom**: after `kubectl apply` + `kubectl rollout restart`, the new
Prometheus pod went `CrashLoopBackOff` with `opening storage failed:
lock DB directory: resource temporarily unavailable`, while the *old*
pod stayed `Running` indefinitely.

**Root cause**: both Deployments use the default `RollingUpdate`
strategy. At `replicas: 1`, `maxUnavailable: 25%` rounds down to `0`,
so Kubernetes refuses to kill the old pod until the new one reports
`Ready`. But the new pod can never become `Ready`, because
Prometheus's TSDB takes an exclusive lock on its data directory, which
the old, still-running pod was still holding — a structural deadlock
for any single-replica Deployment backed by a PVC that only one
process can open at a time. Not specific to this Wave 2 change; it was
latent since Wave 1 and would trigger on any future edit that touches
the Prometheus Deployment or its config.

**Fix**: manually broke the immediate deadlock (`kubectl scale rs
<old-replicaset> --replicas=0`, forcing the old pod to release the
lock), then added `strategy: {type: Recreate}` to both this repo's and
grc-access-ai's `k8s/prometheus/deployment.yaml` so future changes kill
the old pod first instead of racing it against the new one. Verified
the fix works, not just assumed: grc-access-ai's Prometheus rolled out
cleanly on the very next config change with no manual intervention
needed.

### 13.7 Live test: real crash-loop, real alert, real SNS delivery

Per instruction, tested with an actual fired alert, not a dry run.
Created a throwaway pod deliberately designed to fail
(`docker.io/library/busybox:1.36`, `command: exit 1`), in **grc-p1**
specifically — this exercises the full cross-repo path end-to-end
(grc-p1's Prometheus → this repo's shared Alertmanager → SNS), a more
complete test of the "single shared instance" decision than testing
only within this repo's own namespace would have been.

Timeline (for reproducing this for a later recording, per instruction):
1. Applied the test pod. Restart count climbed immediately;
   `CrashLoopBackOff` state confirmed via `kubectl describe pod`
   within ~3 minutes (`Waiting: CrashLoopBackOff`, 4+ restarts).
2. First check of `kube_pod_container_status_waiting_reason` in
   kube-state-metrics' raw `/metrics` output came back **absent** for
   the test pod — not a bug, just the crash-loop backoff window still
   being short (10s/20s/40s/80s exponential backoff) at that point, so
   kube-state-metrics' scrape sometimes caught the container mid-brief-
   `Running` between crashes rather than `Waiting`. Confirmed via
   `kube_pod_status_phase{phase="Running"} 1` at that exact moment.
   Waited for the backoff window to widen (the interval that actually
   matters for reliably tripping the `for: 2m` rule condition), rather
   than guessing false-negative.
3. `kube_pod_container_status_waiting_reason{reason="CrashLoopBackOff"}
   == 1` for `wave2-alert-test-crashloop` confirmed present and stable
   at `19:22:59Z` (`kube-state-metrics` `/metrics`, direct check).
   grc-p1's Prometheus rule flipped to `pending` at the same timestamp
   (`activeAt: 2026-08-20T19:22:59Z` via `/api/v1/rules`).
4. Rule flipped `pending` → **`firing`** at `19:25:07Z` (confirmed via
   a background poll loop against `/api/v1/rules`, not a fixed sleep —
   the exact `for: 2m` window plus one evaluation cycle).
5. Alertmanager's `/api/v2/alerts` confirmed the alert arrived,
   `startsAt: 2026-08-20T19:24:59.230Z`, routed to receiver
   `sns-infra-alerts` — the full path from Prometheus rule to
   Alertmanager receiver worked exactly as configured, cross-namespace.
6. Alertmanager's own logs showed **no errors** in the
   `group_wait: 30s` window after the alert started (Alertmanager only
   logs notification failures at default log level, not successes —
   silence here is consistent with success but isn't proof on its own,
   so cross-checked independently):
   ```
   aws cloudwatch get-metric-statistics --namespace AWS/SNS \
     --metric-name NumberOfMessagesPublished \
     --dimensions Name=TopicName,Value=wave2-infra-alerts ...
   → Sum: 1.0, Timestamp: 2026-08-20T15:25:00-04:00 (19:25:00Z)
   ```
   Matches the alert's firing time exactly. Also checked
   `NumberOfNotificationsDelivered` (**1.0**) and
   `NumberOfNotificationsFailed` (**0.0**) for the same window —
   **definitive, AWS-side confirmation** that Alertmanager published
   the message and SNS delivered it to the confirmed email subscription
   (`[redacted]`), not an inference from "no errors seen."
7. Test pod deleted (`kubectl delete pod wave2-alert-test-crashloop -n
   grc-p1`) and confirmed no `CrashLoopBackOff` series remained in
   kube-state-metrics afterward — clean teardown, nothing left running.
   The rule API briefly still showed `firing` immediately after
   deletion (evaluation-interval lag catching up to the now-gone
   series, not a real re-fire) — expected, self-resolves within one
   more evaluation tick, not chased further since the underlying data
   was already confirmed gone.

**Result: real, end-to-end confirmed.** A genuinely triggered
Kubernetes condition (not a synthetic Alertmanager test alert) flowed
through the full pipeline — kube-state-metrics → Prometheus rule
evaluation → Alertmanager routing → SNS publish → email delivery —
with independent AWS-side proof at the final step, not just "the
pieces all look wired up correctly."

## 14. Jenkins cluster access scoped down — ServiceAccount + Role, not cluster-admin (2026-08-21)

**Framing: this was the real boundary, not the containerd.sock issue in
item 2 below.** A prior investigation this session (containerd.sock
root-dependency options — group/ACL relax, a separate privileged
component, etc.) turned up an inconvenient fact along the way:
`jenkins/run.sh` mounts `/home/$USER/jenkins-kubeconfig/config` into
the container, and that file is byte-for-byte `/etc/rancher/k3s/k3s.yaml`
— the cluster-admin kubeconfig — differing only in the server IP
(`127.0.0.1` vs `192.0.2.10`). Jenkins already had unrestricted
`kubectl` cluster-admin over this node, which trivially allows spawning
a privileged pod with a hostPath mount of `/` and running as root —
full node root, reachable today regardless of what the containerd
socket's unix permissions say. Narrowing the socket without fixing this
would have been closing one door while a bigger one stayed open. This
work closes the actual door.

### Step 1 — audit: what the pipeline really does with kubectl

Grepped `grc-access-ai/Jenkinsfile` (the only pipeline touching this
cluster — confirmed no other repo/script/Makefile calls `kubectl`,
`oc`, or `helm`) and every manifest its `Deploy` stage applies.
`NAMESPACE = 'grc-p1'` is hardcoded, no override anywhere.

Every real operation: `kubectl apply` across `k8s/00-namespace.yaml`,
`k8s/db/statefulset.yaml`, `k8s/dashboard/deployment.yaml`,
`k8s/prometheus/{configmap,deployment,pushgateway}.yaml`,
`k8s/grafana/{dashboards-configmap,deployment}.yaml`,
`k8s/ingress/{oauth2-proxy,traefik-route}.yaml`, plus
`kubectl -n grc-p1 set image deployment/grc-dashboard ...` and
`kubectl -n grc-p1 rollout status deployment/grc-dashboard`.

Resource kinds touched, all in `grc-p1` except one: `Service`,
`StatefulSet` (`apps`), `Deployment` (`apps`), `ConfigMap`,
`PersistentVolumeClaim`, `Middleware`/`IngressRoute` (`traefik.io`).
No `kubectl delete` anywhere. No Secrets, no Pods, no other namespace,
no RBAC objects touched by the pipeline at all — none of that was
granted.

**One genuine exception, not a guess**: `00-namespace.yaml` applies a
bare `Namespace` object (nothing else in that file). `Namespace` is
cluster-scoped by Kubernetes' own design — a `Role`/`RoleBinding`
cannot grant access to it regardless of intent. This is the only piece
that legitimately needed a `ClusterRole`.

### Step 2/3 — built

`grc-access-ai/k8s/rbac/jenkins-deployer.yaml` (new, on
`feature/k8s-jenkins-foundation`, not committed):

- `ServiceAccount jenkins-deployer` in `grc-p1`.
- `Role jenkins-deployer` (namespace `grc-p1`): `get, list, watch,
  create, update, patch` on `services`, `configmaps`,
  `persistentvolumeclaims` (core), `deployments`, `statefulsets`
  (`apps`), `middlewares`, `ingressroutes` (`traefik.io`). No `delete`.
- `RoleBinding jenkins-deployer` binding the above in `grc-p1`.
- `ClusterRole grc-p1-jenkins-ns-bootstrap`: `create` on `namespaces`
  (can't be `resourceNames`-restricted — the object doesn't exist yet
  at authorization time), plus a separate rule for `get, patch` on
  `namespaces` pinned to `resourceNames: ["grc-p1"]`. No `list`/`watch`/
  `delete` on namespaces at all.
- `ClusterRoleBinding grc-p1-jenkins-ns-bootstrap` binding the
  `ServiceAccount` to that `ClusterRole`.

Applied with the admin kubeconfig (`kubectl apply -f
k8s/rbac/jenkins-deployer.yaml`) — all five objects created cleanly.

Token: `kubectl -n grc-p1 create token jenkins-deployer --duration=8760h`
— a bound ServiceAccount token (TokenRequest API, not a legacy
non-expiring Secret-backed token), requested and granted the full
1-year duration (`exp - iat = 31536000s` exactly, not capped by this
k3s build). Built into a new kubeconfig,
`/home/$USER/jenkins-kubeconfig/config-scoped` (server
`192.0.2.10:6443`, same cluster CA as before, `namespace: grc-p1`
in the context). **This token expires 2027-08-21 — needs rotation
before then**, same operational pattern as this project's existing
Postgres password rotation (§12.7). The old cluster-admin file
(`.../jenkins-kubeconfig/config`) was left on disk, unmounted, as a
rollback fallback — not deleted.

`jenkins/run.sh`'s kubeconfig mount line changed from `.../config` to
`.../config-scoped`; comment block updated explaining the swap. Jenkins
container recreated with the new mount (`podman stop/rm` +
`bash jenkins/run.sh`) — `jenkins_home` is a named volume, so this was
a clean, reversible restart, no data loss.

### Step 4 — tested

**Full pipeline run — honest result, not overstated:** triggered the
real `grc-access-ai` Jenkins job via its API (build #14). It reached
the `Build` stage and failed at the exact same step as before —
`ctr --address /run/k3s/containerd/containerd.sock ... images import -`
→ `permission denied`. **This is item 2 below, unrelated to and not
fixed by this session's RBAC work** — the pipeline never reaches
`Deploy approval`/`Deploy` while that's broken, so it could not be used
to exercise the new scoped kubeconfig end-to-end as originally hoped.
Flagging this plainly rather than claiming a full green run that didn't
happen.

**What was actually run instead, faithfully**: inside the same
`jenkins` container, in the same workspace build #14 had already
checked out, ran the `Deploy` stage's exact command sequence, in the
same order, targeting the currently-live image tag (`localhost/grc-access-ai:10`,
not a fabricated one) so the test wouldn't push the live
`grc-dashboard` deployment to a nonexistent image:

```
kubectl apply -f k8s/00-namespace.yaml
kubectl apply -f k8s/db/statefulset.yaml
kubectl apply -f k8s/dashboard/deployment.yaml
kubectl apply -f k8s/prometheus/configmap.yaml -f k8s/prometheus/deployment.yaml
kubectl apply -f k8s/prometheus/pushgateway.yaml
kubectl apply -f k8s/grafana/dashboards-configmap.yaml -f k8s/grafana/deployment.yaml
kubectl apply -f k8s/ingress/oauth2-proxy.yaml -f k8s/ingress/traefik-route.yaml
kubectl -n grc-p1 set image deployment/grc-dashboard dashboard=localhost/grc-access-ai:10
kubectl -n grc-p1 rollout status deployment/grc-dashboard --timeout=120s
```

All nine commands succeeded under the scoped `jenkins-deployer`
identity — no RBAC denials. `rollout status` completed
("successfully rolled out"), confirmed the resulting pod
`Running 1/1`, and confirmed the live service still answered
(`curl -sk https://localhost/ -H "Host: grc-dashboard.lab"` → `302`,
same as before the test) — the workload was left in the same healthy
state it started in.

**Negative — genuinely denied, not just untested.** Same scoped
kubeconfig, all seven probes returned `Forbidden`:

| Probe | Result |
|---|---|
| `get secrets -n grc-p1` | denied — `cannot list resource "secrets"` |
| `get pods -n kube-system` | denied — `cannot list resource "pods" ... in "kube-system"` |
| `create clusterrolebinding ... --clusterrole=cluster-admin` | denied — `cannot create resource "clusterrolebindings" ... at the cluster scope` |
| `get namespace kube-system` | denied — `cannot get resource "namespaces" ... "kube-system"` |
| `patch namespace default` | denied — `cannot get resource "namespaces" ... "default"` |
| `get namespaces` (list, no name) | denied — `cannot list resource "namespaces" ... at the cluster scope` |
| `delete deployment/grc-dashboard -n grc-p1 --dry-run=server` | denied — `cannot delete resource "deployments"` |

**Specific proof requested for the `resourceNames` restriction**: the
two probes above (`get namespace kube-system`, `patch namespace
default`) confirm the ClusterRole's `resourceNames: ["grc-p1"]` isn't
just decorative — both were denied with the same "cannot get resource
namespaces" error pattern as if no `get` verb existed for them at all.
Paired with a positive control, `get namespace grc-p1`, which
succeeded (`grc-p1  Active  8d`) — proving the restriction is precisely
scoped to the one name, not either wide open or accidentally blocking
everything.

**`deployments -n keycloak`** (unrelated namespace, not in scope) was
also checked and denied, confirming the `Role` doesn't leak beyond
`grc-p1` even for resource kinds it does grant elsewhere.

### Old grant vs. new grant, summarized

- **Before**: `system:masters` cluster-admin, via `k3s.yaml`, identical
  credential to the node's own root kubeconfig — every verb, every
  resource, every namespace, cluster-wide.
- **After**: `system:serviceaccount:grc-p1:jenkins-deployer` — nine
  namespaced verbs on seven resource kinds in `grc-p1` only, plus
  `create`/scoped-`get`/scoped-`patch` on exactly one `Namespace` by
  name. No Secrets, no other namespaces, no RBAC self-service, no
  delete, cluster-wide access reduced to a single named object.

## 15. containerd.sock resolved — scoped sudo dead-ended, group/ACL relax worked (2026-08-21)

Closes item 2 above for real. First full green Jenkins run
(Lint→Test→Build→Deploy→SUCCESS) since Wave 1 — build #16, verified
live, not just "pipeline exited 0."

### Attempt 1 — scoped sudo — architecturally dead, not a config mistake

Tried first, per the plan: `sudo` installed in `jenkins/Dockerfile`,
a `sudoers.d` drop-in granting exactly one fixed command (no wildcard
args) — `jenkins ALL=(root) NOPASSWD: /usr/bin/ctr --address
/run/k3s/containerd/containerd.sock -n k8s.io images import -`,
confirmed byte-for-byte against the live Jenkinsfile, not assumed.
Image rebuilt, container swapped (`jenkins-pre-sudo-rollback`
preserved). `sudo -l` showed exactly the one command; three
adjacent-but-different probes (`images ls`, a different `-n` value, no
`-n` at all) were all correctly denied at the sudo authorization layer
— the sudoers scoping itself was exactly as narrow as intended.

**But the one granted command still failed** — `permission denied`
dialing the socket, even under `sudo`. Root cause, confirmed via
`podman inspect jenkins`'s `UidMap` (`0:1:1000`, `1000:0:1`,
`1001:1001:64536`) cross-referenced against `$USER`'s subuid range
(`524288:65536`): this container runs `--userns=keep-id`, which maps
container UID 1000 (`jenkins`) to real host UID 1000 (`$USER`) —
that part works — but container UID **0** (root, what `sudo`
escalates to) maps to real host UID **524288**, an ordinary
unprivileged subordinate UID, never real host root. `containerd.sock`
is owned by the actual host root:root (UID/GID 0). Rootless Podman
containers can never produce real UID 0 from inside their namespace —
that's the entire security guarantee rootless mode provides — so no
sudoers configuration, however narrow, can cross that boundary. This
is a kernel-enforced namespace fact, not a permissions gap.

**Cleanly reverted, nothing committed**: `jenkins/Dockerfile`'s sudo
install + `COPY`/`visudo` block removed, `jenkins/sudoers.d/` deleted,
`grc-access-ai/Jenkinsfile`'s `sudo` prefix on both `ctr` invocations
reverted via `git checkout --`. Never reached a committed state, so
this was a clean revert with no history to unwind.

### Attempt 2 — socket group/ACL relax — this is what worked

Per the original containerd.sock investigation's option 2, now
actually built:

1. **`containerd` group created** on the host (gid 1002),
   `$USER` added to it (`usermod -aG containerd $USER`).

2. **Durable socket group ownership via k3s's containerd config
   template.** k3s v1.36.3+k3s1 generates containerd config schema
   v3 — confirmed live (`sudo cat .../config.toml`'s own header:
   "File generated by k3s. DO NOT EDIT. Use config-v3.toml.tmpl
   instead") — this exact filename, **not** the older
   `config.toml.tmpl` name generic k3s docs/memory would suggest for
   older containerd config versions. Wrote
   `/var/lib/rancher/k3s/agent/etc/containerd/config-v3.toml.tmpl` as
   a full static copy of the generated config with `gid = 1002` added
   to its `[grpc]` block, rather than importing k3s's base template
   and appending a second `[grpc]` block — TOML doesn't allow
   redeclaring the same table twice in one document, and the base
   output already has one.

   **Self-inflicted bug, found and fixed live**: the first version of
   this file explained *why* the base-template-import mechanism
   wasn't used, and in that explanation, literally wrote out the
   Go-template invocation syntax as an example. That file is itself
   run through Go's `text/template` engine before containerd reads
   it, and the engine has zero awareness of TOML's `#` comment
   syntax — it scans the raw file for template delimiters anywhere,
   including inside what was meant to be a comment. It executed for
   real, splicing the entire base config into the middle of the
   comment and leaving a stray backtick behind, which broke the
   rendered TOML (`invalid character at start of key` at row 66,
   confirmed via `/var/lib/rancher/k3s/agent/containerd/containerd.log`).
   **This took the whole k3s control plane down** — containerd
   crash-looping on the bad config, `systemctl status k3s` cycling
   `activating`/`failed` every ~9s. Diagnosed via the containerd log
   file directly (not the k3s journal, which only logged "containerd
   exited: exit status 1" with no detail), rewrote the file with the
   template syntax removed from the prose entirely, redeployed —
   `Restart=always` picked it up within seconds, `systemctl is-active
   k3s` → `active`.

   **Pod survival verified, not assumed**: captured `kubectl get pods
   -A -o wide` before and after the restart and diffed them. Every
   pod's `RESTARTS` count was byte-identical before/after (only `AGE`
   advanced with real elapsed time, and one `pam-sim` CronJob fired
   on its own schedule mid-window) — confirming containerd's
   persistent shims genuinely kept every running container alive
   across the daemon restart, not just "should have." One transient
   readiness flap on `metrics-server` (still `RESTARTS: 4`, unchanged)
   self-cleared within 15s and was confirmed, not left dangling.

   Socket after restart: `srw-rw----. root containerd
   /run/k3s/containerd/containerd.sock` — durable group ownership,
   set by containerd itself at socket-creation time, survives any
   future restart with no race (unlike a raw `setfacl`, which lives on
   `/run`'s tmpfs and would be wiped on every restart).

3. **`--group-add keep-groups` added to `jenkins/run.sh`.** Forwards
   `$USER`'s real host supplementary groups — specifically the new
   `containerd` group — into the container's actual process
   credentials. Image rebuilt from the now-reverted (sudo-free)
   Dockerfile, container swapped (`jenkins-pre-groupfix-rollback`
   preserved; four rollback containers now exist total —
   `jenkins-old-root-rollback`, `jenkins-pre-buildx-rollback`,
   `jenkins-pre-sudo-rollback`, `jenkins-pre-groupfix-rollback` — all
   stopped, not pruned, same "separate decision" stance as earlier in
   this log).

### A testing gotcha worth recording on its own

Initial verification used `podman exec jenkins ctr ...` and it still
failed with `permission denied`, despite `id` inside the container
showing the `containerd` group present. Didn't take that at face
value — checked the real, unnamespaced kernel view via
`/proc/<host-pid>/status`, comparing three different processes:

- PID 1 (`tini`, the container's actual entrypoint): `Groups: 10 1000
  1002` — has it.
- A process from `podman exec -d jenkins sleep 120`: `Groups: 10
  1000` — **missing 1002**.
- PID 2 (`java`, the real Jenkins process, direct child of PID 1 —
  the actual parent of every pipeline `sh` step): `Groups: 10 1000
  1002` — has it.

`podman exec` on this Podman version doesn't inherit the same
supplementary-group forwarding as the container's original entrypoint
process tree — it's a distinct exec path with its own credential
resolution. Testing the fix via `podman exec` would have produced a
false negative. The real pipeline's shell steps are children of PID 2
via normal fork/exec, which does have the group — confirmed directly
rather than trusted, then proven for real by the actual pipeline run
below.

### Real pipeline, end to end, build #16

Triggered via the Jenkins API (same admin token as build attempts
15/#12 earlier this Wave). This time:

- **Build stage**: `ctr --address /run/k3s/containerd/containerd.sock
  -n k8s.io images import -` succeeded for real, no `sudo`, no
  permission error — `unpacking localhost/grc-access-ai:16
  (sha256:b60a...)...done`, for both the `:16` and `:latest` tags.
  First time this step has ever worked in this Wave.
- **Deploy approval**: manual `input` gate, approved via the API
  (`.../input/<id>/proceedEmpty`).
- **Deploy stage**: all `kubectl apply`/`set image`/`rollout status`
  calls ran under the scoped `jenkins-deployer` identity (§14) —
  `deployment.apps/grc-dashboard image updated`,
  `deployment "grc-dashboard" successfully rolled out`.
- **Result: `SUCCESS`.**

**Live-verified, not just "pipeline said so"**: `kubectl -n grc-p1 get
deploy grc-dashboard -o jsonpath='{.spec...image}'` →
`localhost/grc-access-ai:16` (a genuinely new tag built this run, not
the stale `:10` used for the manual test in §14); new pod `1/1
Running`, old pods cleanly `Terminating`; Traefik ingress still
answering `302` afterward, same as every prior check this Wave.

### Honest closing caveat, as asked

Socket access is still node-root-equivalent, regardless of which
account holds it — a process with access to
`/run/k3s/containerd/containerd.sock` can run arbitrary containers as
root on this node via the CRI/containerd API, same as before. Moving
that access from "the whole Jenkins container runs as root" to "the
non-root `jenkins` user is a member of a group that can reach the
socket" does **not** shrink that specific capability. What it actually
buys: Jenkins is no longer root for anything *else* — the filesystem,
other mounts, every other process on the node — narrowing everything
around the socket rather than the socket's own reach. Combined with
§14's kubeconfig fix (which *did* close a real, larger door — full
cluster-admin, not just this one node-root-equivalent socket), the
net effect this Wave is a materially smaller blast radius for a
compromised Jenkins pipeline, even though this one specific capability
is unchanged in kind.

## 16. Event-type breakdown panels — auth failures, admin actions, TOTP enrollment (2026-08-21)

Three new panels on the existing "Keycloak IAM — Wave 1 Foundation"
dashboard (not a new dashboard — these are breakdowns by event type,
genuinely distinct in shape from the three existing panels: a single
Prometheus counter, a point-in-time gauge, and a raw recent-list
table). Same discipline as every other Wave 2 panel: real schema
confirmed first, queries built against real data, verified against a
real baseline, negative-tested where a new grant was involved.

### Step 1 — real schema and data, confirmed before designing anything

Connected directly to `postgres-0` (the same "Keycloak Postgres
(rehearsal)" Grafana already uses). `event_entity` — distinct from the
already-granted `admin_event_entity` — existed but was not yet granted
to `grafana_readonly`. Real content at the time of investigation: 24
rows, exactly two types — `LOGIN_ERROR` (19: 18× `invalid_user_credentials`,
1× `user_not_found`) and `USER_DISABLED_BY_TEMPORARY_LOCKOUT` (5),
all from 2026-08-12 across 3 users — reads like a genuine brute-force/
lockout test scenario. `admin_event_entity`: 19 rows, real breakdown
across 9 `operation_type`/`resource_type` pairs. Realm config confirmed
logging is genuinely active (`fintech-lab-rehearsal`:
`events_enabled=true`, `admin_events_enabled=true`,
`admin_events_details_enabled=true`) — not a misconfiguration story.

**The real blocker**: zero TOTP-related rows existed anywhere.
`credential` (already granted) had 0 rows with `type='otp'` — nobody
has ever completed TOTP enrollment in this environment, consistent
with the existing "TOTP Enrollment Progress" gauge panel's honest 0%.
No `UPDATE_TOTP` or similar type in `event_entity` either. Confirmed
with the user this was a real gap, not a query problem, and got
explicit direction: generate one genuine enrollment rather than build
against empty data or skip the panel.

### Step 2 — a real TOTP enrollment, driven through Keycloak's actual flow

Created a throwaway user (`wave2-panel-test`, `fintech-lab-rehearsal`)
via the Admin API, set a password, then drove the **real** browser
enrollment flow with `requests` (PKCE required by the `account-console`
client — `Missing parameter: code_challenge_method` on the first
attempt, added it) rather than fabricating a row: GET the auth
endpoint with `kc_action=CONFIGURE_TOTP`, submit the login form, handle
an intermediate `VERIFY_PROFILE` required action (this user had no
`firstName`/`lastName`), reach the TOTP setup page, compute a real
TOTP code from the issued secret (RFC 6238 HMAC-SHA1, implemented with
stdlib only — no `pyotp` in this project, and verified my
implementation against the RFC's own published test vector before
trusting it), and submit.

**Two real bugs found and fixed, not assumed correct on the first
try**: (1) the QR-mode page's hidden `totpSecret` form field is *not*
the base32 secret — it's an opaque value Keycloak uses internally;
the actual secret to compute the code from is the human-readable text
on the `mode=manual` page (`id="kc-totp-secret-key"`). First attempt
decoded the wrong one and got `binascii.Error: Non-base32 digit
found`. (2) Second attempt used the correct secret to *compute* the
code but then overwrote the form's hidden `totpSecret` field with a
"cleaned" version of it before submitting — silently invalidating the
round-trip and producing `Invalid authenticator code.` every time.
Fixed by passing the hidden field through unmodified and only adding
the computed `totp` value. Confirmed working via the actual success
signal (redirect to `.../account/?session_state=...`, not a page-text
guess) and then in Postgres directly.

**Confirmed real event-type string**: `UPDATE_TOTP` — plus, as a
side effect of the same enrollment, `LOGIN`, `UPDATE_CREDENTIAL`,
`VERIFY_PROFILE` (×2), and `UPDATE_PROFILE` all fired for real too.
Noted honestly: this test procedure also added 2 `LOGIN_ERROR`/
`invalid_request` rows to `event_entity` from earlier attempts before
PKCE was added, and 2 admin-action rows (`CREATE USER`, `ACTION USER`/
reset-password) to `admin_event_entity` from the Admin API calls used
to create the test user — real rows, genuinely test-generated, not
scrubbed (see cleanup note below for why).

### Step 3 — `grafana_readonly` scope updated, negative-tested first

Confirmed `grafana_readonly` was denied on `event_entity`
(`permission denied for table event_entity`) *before* granting
anything — the actual prior scope, not assumed. Granted
`SELECT ON public.event_entity` (`k8s/postgres/grafana-readonly-role.sql`
updated with the incremental grant + rationale). Confirmed positive
access afterward, and confirmed it's still denied on an unrelated
table (`client`) — the grant is exactly one table wider, nothing else.

### Step 4 — panels built, and a provisioning discovery along the way

Attempted to build via `POST /api/dashboards/db` as asked — got
`"Cannot save provisioned dashboard"`. This dashboard is file-
provisioned (`provisioned: true` in its own metadata, sourced from the
`grafana-dashboards` ConfigMap built from `k8s/grafana/dashboard.json`
— see `k8s/grafana/deployment.yaml`), and Grafana's file provisioner
rejects direct API saves on provisioned dashboards by design (no
`allowUiUpdates` override configured here). Adapted: verified every
panel's exact query through Grafana's real query pipeline instead
(`POST /api/ds/query` — proves datasource + role + query all work
end-to-end through Grafana itself, not just raw `psql`), then wrote
the three panels into `k8s/grafana/dashboard.json` (the actual source
of truth this project already uses), reapplied the ConfigMap
(`kubectl create configmap grafana-dashboards --from-file=... --dry-run=client -o yaml | kubectl apply -f -`,
matching `k8s/README.md`'s own documented command), and restarted the
Grafana deployment to pick it up immediately. Confirmed all 6 panels
present in the live dashboard afterward via the API.

Real datasource UID used: `PF92677DA53C9B595` (from `/api/datasources`
— the actual postgres datasource UID), not the display-name string
`"Keycloak Postgres (rehearsal)"` the three *existing* panels use.
Incidental finding, not fixed: those three keep working via Grafana's
legacy name-fallback resolution, which is out of scope for this task —
flagging it here so it doesn't look like an oversight later.

Panels added:
- **"Auth Failures — Event Type Breakdown"** (`id: 4`, timeseries):
  `event_entity` grouped by `type` (`LOGIN_ERROR`,
  `USER_DISABLED_BY_TEMPORARY_LOCKOUT`), hourly buckets.
- **"Admin Actions — Breakdown by Operation/Resource"** (`id: 5`,
  barchart): `admin_event_entity` grouped by `operation_type` +
  `resource_type`.
- **"TOTP Enrollment Events"** (`id: 6`, table): `event_entity` filtered
  to `type = 'UPDATE_TOTP'`.

### Step 5 — verified against real baselines

Each query run both directly (`psql -U grafana_readonly`) and through
Grafana's `/api/ds/query`, same result both ways:

| Panel | Real result |
|---|---|
| Auth Failures Breakdown | 6 rows: 5 `LOGIN_ERROR` time-buckets (2026-08-12) + 1 `USER_DISABLED_BY_TEMPORARY_LOCKOUT` bucket + 1 `LOGIN_ERROR` bucket from this session's own test noise (2026-08-21) |
| Admin Actions Breakdown | 9 categories, `CREATE USER` and `ACTION USER` both at 4 (up from 3 — this session's test-user creation + password reset) |
| TOTP Enrollment Events | exactly 1 row — the real enrollment from Step 2 |

### Step 6 — cleanup

Deleted the throwaway `wave2-panel-test` user via the Admin API
(`204`). Confirmed cascade: `credential` back to 0 `otp` rows.
**Deliberately did not touch `event_entity`** — confirmed the
`UPDATE_TOTP` row (and the other rows this session added) are still
there. `event_entity` has no FK to `user_entity` (confirmed via
`\d event_entity` — by design, Keycloak's own event log is meant to
outlive the accounts it references, same reason a real audit trail
doesn't get scrubbed when an employee leaves). Scrubbing it would have
undermined the actual point of building an audit-log panel in the
first place.

### Summary of what changed

- `k8s/postgres/grafana-readonly-role.sql` — `event_entity` grant added.
- `k8s/grafana/dashboard.json` — 3 new panels.
- Live: `grafana_readonly` role, `grafana-dashboards` ConfigMap, and the
  Grafana Deployment all updated to match, restarted, and re-verified.
- No lasting synthetic state: test user and its OTP credential are
  gone; the events they genuinely produced remain, same as any other
  real historical action would.

## 17. Per-workload ServiceAccount audit — last remaining Wave 2 item (2026-08-21)

Audited every Deployment/StatefulSet/Job/Pod in the `keycloak`
namespace live (`kubectl get ... -o custom-columns=...serviceAccountName`),
not assumed — this Wave has already found "assumed fine" wrong three
times (Grafana's superuser Postgres role, grc-dashboard's zero RBAC,
the cluster-admin kubeconfig), so the same discipline applied here too.

### Audit table

| Workload | Kind | Before | Calls K8s API? | After |
|---|---|---|---|---|
| `keycloak-operator` | Deploy | `keycloak-operator` | Yes — it's the operator | Unchanged, already correct |
| `kube-state-metrics` | Deploy | `kube-state-metrics` | Yes — its whole purpose | Unchanged, already correct |
| `alertmanager` | Deploy | `default` | No (static config, no `--cluster.*` peer flags) | `automountServiceAccountToken: false` |
| `grafana` | Deploy | `default` | No (Prometheus + Postgres datasources only) | `automountServiceAccountToken: false` |
| `prometheus` | Deploy | `default` | No (`static_configs` only, confirmed no `kubernetes_sd_configs`) | `automountServiceAccountToken: false` |
| `postgres` | StatefulSet | `default` | No | `automountServiceAccountToken: false` |
| `kc-toolbox` | bare Pod | `default` | No (Keycloak Admin API + Postgres client only) | `automountServiceAccountToken: false` (already stale/`Completed`, kept per the user's call rather than deleted) |
| **`keycloak-rehearsal`** | StatefulSet (operator-managed) | `default` | **Yes — genuinely** | **New `keycloak-rehearsal` SA + Role** |

### The one real finding

`keycloak-rehearsal` (the actual Keycloak pod) was running as `default`
while genuinely needing the K8s API: `KC_CACHE_STACK=kubernetes` on the
CR-generated StatefulSet configures JGroups/Infinispan clustering to
discover peers via `KUBE_PING`, confirmed live in its own startup logs
("Starting JGroups channel... with stack kubernetes-patched"). Tested
whether `default` could actually do what that requires, rather than
assuming the "no members discovered... creating cluster as coordinator"
log line meant it was working: `kubectl auth can-i list pods
--as=system:serviceaccount:keycloak:default -n keycloak` → **no**.
Discovery has been silently unable to list peers this whole time —
invisible only because this is a single-replica deployment, where
"found zero peers" and "was denied outright" produce the identical log
line. Scaling to 2+ replicas today would silently fail to cluster.

**Role**: `get/list/watch` on `pods`, namespace-wide — the actual
ceiling of what RBAC can express here, not a scoping shortcut. `list`
cannot be restricted by label selector at the RBAC layer; JGroups does
its own label filtering client-side after listing. No narrower grant
is possible for this mechanism (flagged to the user before
implementing, since it's broader visibility than this Wave's other
grants — confirmed as acceptable given there's no alternative).

**Applied via** `spec.unsupported.podTemplate.spec.serviceAccountName`
on the Keycloak CR (`k8s/keycloak/keycloak-cr.yaml`) — confirmed via
`kubectl explain keycloak.spec.unsupported.podTemplate.spec` that this
field genuinely exists and is the supported escape hatch for pod-spec
fields the CRD doesn't expose directly, same pattern as
`spec.networkPolicy` being used instead of hand-editing the
operator-generated NetworkPolicy earlier this Wave. Editing the
generated StatefulSet directly would have been reverted on the next
reconcile.

### Applied and verified

- `k8s/keycloak/rbac.yaml` (new) + CR update applied; operator
  reconciled the StatefulSet within seconds
  (`kubectl explain` confirmed field, then observed live:
  `spec.template.spec.serviceAccountName` flipped to
  `keycloak-rehearsal`); pod rolled `1/1 Running`, `kubectl auth can-i
  list pods --as=system:serviceaccount:keycloak:keycloak-rehearsal`
  → **yes**. Same JGroups log line as before
  ("no members discovered... creating cluster as coordinator") but now
  a genuine result, not a masked failure.
- Real login/token issuance re-verified post-restart (`admin-cli`
  password grant against `master`, real `access_token` returned).
- Prometheus targets: `up` for both `keycloak` and
  `kube-state-metrics` jobs.
- Grafana: `/api/health` OK, dashboard listing OK, and a real
  Postgres-backed panel query (`SELECT count(*) FROM
  admin_event_entity`) executed successfully through Grafana's own
  query API post-restart — proves the datasource credentials (unrelated
  to `automountServiceAccountToken`, stored in a separate Secret)
  weren't disturbed by any of this.
- All other pods in the namespace confirmed `1/1 Running` after their
  rollouts.

## Open items for next session

1. ~~Add `docker-buildx-plugin` to `jenkins/Dockerfile`~~ — done this
   session (9.1–9.3); correct package name was `docker-buildx`, not
   `docker-buildx-plugin`, and no `buildx create --use` step was
   needed. `docker build --load` is confirmed working end-to-end.
2. ~~Reconcile the non-root Jenkins goal with the Build stage's
   root-dependent `/run/k3s/containerd/containerd.sock` access~~ —
   done (§15): scoped sudo was tried first and found structurally
   non-viable (rootless `--userns=keep-id` means container root never
   maps to real host root, confirmed via `UidMap` decode — no sudoers
   config can cross that). Pivoted to a `containerd` group + durable
   socket group-ownership via a k3s containerd config template +
   `--group-add keep-groups` on `run.sh`. Build #16 completed
   `Lint→Test→Build→Deploy` end to end with `SUCCESS`, live-verified
   against the running cluster — first full green run since Wave 1.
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
   external Podman-Keycloak host (192.0.2.10), AWS Bedrock/SNS
   egress from `grc-p1`, and in-namespace scrape/service traffic for
   Prometheus, Grafana, cert-db, and pushgateway on both sides. Real
   Wave 3 candidate, not a quick follow-up.
7. ~~Rotate `postgres-credentials`' `PG_PASSWORD`~~ — done (§12.7):
   `ALTER ROLE keycloak WITH PASSWORD ...` against live Postgres (not
   just a Secret update + restart, which wouldn't have actually changed
   anything — confirmed the official image only applies
   `POSTGRES_PASSWORD` on first-ever init), Secret updated to match,
   Keycloak restarted and re-verified live via a real OIDC query.
   `kc-toolbox` also references this Secret but isn't currently running
   — nothing to restart there, picks up the new value automatically if
   ever recreated.
8. ~~`k8s/README.md`'s `envsubst` step doesn't actually substitute
   anything~~ — fixed (§12.8): real `${VAR}` placeholders in
   `k8s/grafana/datasources.yaml.example` and
   `k8s/postgres/grafana-readonly-role.sql`, verified with a live
   `envsubst` run against fake values, not just assumed correct from
   the syntax.
