# ADR-0004: Verification methodology — live proof and negative testing over config review

**Status:** Accepted

## Context

This repo's build logs (`docs/WAVE2_BUILD_LOG.md`, and in spirit
`SESSION_JOURNAL.md`'s Wave 1 debugging) show a consistent discipline
that was never written down as a standing rule — it just kept
happening, independently, across unrelated pieces of work: RBAC
grants, NetworkPolicies, image pinning, container ownership fixes,
credential rotation, dashboard panels. The pattern is worth naming
explicitly rather than leaving it implicit, so it's applied
deliberately going forward rather than only when a previous session
happened to model it.

The core problem this addresses: infrastructure work is easy to
under-verify. A `GRANT` statement, a `NetworkPolicy` YAML file, or a
version-tag bump can all *look* correct on inspection while being
subtly wrong in ways that only show up under a real request, a real
denial attempt, or a real restart. Several times in this project's own
history, the gap between "looks right" and "is right" was where the
actual bug lived.

## Decision

Adopt, as standing practice, five specific verification habits — each
grounded below in a real instance from this repo's own build log, not
asserted in the abstract:

### 1. Negative-test every grant or policy, not just the positive case

A grant is only proven once you've also shown what it *refuses*.
Three real instances:

- **NetworkPolicy** (§10.3): after scoping Keycloak's ports to Traefik
  and Prometheus, a throwaway `curlimages/curl` pod with no matching
  labels was actually run against both `:9000` and `:8443` —
  `HTTP 000` (connection refused/timeout) on both — confirming the
  default-deny was real and enforced, not just applied and assumed.
- **`grafana_readonly`** (§12.5): after scoping the role to `SELECT`
  on exactly 3 tables, three distinct denial types were proven, not
  just declared from the `GRANT` syntax: `UPDATE user_entity` (a write
  attempt on an *in-scope* table) → `permission denied for table
  user_entity`; `SELECT * FROM realm` (an out-of-scope table) →
  `permission denied for table realm`; `CREATE TABLE
  grafana_readonly_test (...)` (schema-level DDL) → `permission denied
  for schema public`. All three genuinely rejected under a real
  connection as that role, not inferred from the grant statement.
- **The Namespace `ClusterRole`'s `resourceNames` restriction**
  (§14): `get namespace kube-system` and `patch namespace default`
  both denied with the identical error pattern as if no `get` verb
  existed at all — paired with a positive control, `get namespace
  grc-p1`, which succeeded. The pairing is what proves the
  restriction is *precisely* scoped to one name, not either wide open
  (positive alone wouldn't show that) or accidentally blocking
  everything (negative alone wouldn't show that either).

### 2. Live verification over config review

"The file looks right" and "it's actually running that" are different
claims, and only the second one matters.

- **Postgres image pin** (§11.2): pinning `postgres:16` to
  `postgres:16.15` and confirming the version string matched would
  have skipped the actual question — whether that tag, *today*,
  resolves to the same bytes already running. The registry's
  top-level digest for `16.15` didn't match the running image's
  cached digest (a multi-arch index re-sign, not a rebuild). Resolved
  by comparing the amd64 *platform-manifest* digest specifically
  (`crictl ps -o json`'s `imageRef`, an OCI config digest, cross-checked
  against the platform manifest's own `config.digest`) — exact match,
  the closest available proof short of a full layer diff.
- **TOTP enrollment events panel** (§16, Steps 1–2): `event_entity`
  had zero TOTP-related rows. Rather than guess Keycloak's event-type
  string from generic docs and ship an unverified filter, a real
  enrollment was driven through Keycloak's actual browser flow (PKCE,
  a required-action detour, two real bugs found and fixed along the
  way — see principle 4) until a genuine `UPDATE_TOTP` row existed to
  confirm the panel against.
- **Grafana provisioning surviving a real restart** (§16, Step 4): the
  three new panels were written into `k8s/grafana/dashboard.json`, the
  `grafana-dashboards` ConfigMap was reapplied, and the Grafana
  Deployment was restarted — then all 6 panels were confirmed present
  in the *live* dashboard via the API afterward, not assumed correct
  because the file was correct. (Not a `podman-compose` recreate —
  this project's Grafana is K8s-provisioned, not compose-based — but
  the same principle: a provisioning mechanism is only proven once
  you've watched it survive the exact teardown/recreate cycle it's
  supposed to survive.)

### 3. Re-test under the exact conditions that broke a prior attempt

A fix that hasn't been tested against the specific scenario that broke
the original isn't verified, it's hoped.

- **The `jenkins_home` ownership fix** (§2): the first fix attempt
  (`podman unshare chown -R 1000:1000`) was verified wrong by direct
  `stat` checks — it had taken the tree from "3,502 broken, 6,121
  fine" to "9,629 broken, 0 fine." The corrected fix (`chown -R 0:0`)
  was verified by re-running the *identical* audit metric that
  exposed the first failure — real UID ownership counts — not a
  softer "seems to work now" check: `9,629 == 9,629` against the
  pre-fix backup, `secrets/` readable directly as `$USER`.
- The sharpest instance of this pattern is in the companion
  `grc-access-ai` repo: `/api/launch`'s duplicate-campaign fix was
  itself racy on the first attempt (a TOCTOU race in the
  list-then-create guard), caught only by re-running the exact tight
  double-click timing that reproduced the original bug — see that
  repo's `docs/adr/0001-verification-methodology.md` and
  `docs/WAVE2_BUILD_LOG.md`.

### 4. Correct your own claims when evidence contradicts them, in the open

Two real corrections, documented as corrections rather than quietly
overwritten:

- **The chown UID mistake** (§2): `podman unshare chown -R 1000:1000`
  was proposed, run, and made things *worse* — every previously-correct
  file got reassigned to the wrong UID too. Root cause (namespace-local
  UID 1000 resolves to real host UID 525287 inside `podman unshare`,
  not 1000) documented alongside the wrong first attempt, not silently
  replaced with just the working command.
- **The 3,497 → 3,502 file-count correction** (§1): a first-pass audit
  run as a plain user under-counted `jenkins_home`'s affected files
  because `secrets/` itself (`drwx------`, owned by a subordinate UID)
  returned `Permission denied` and was silently skipped by plain
  `find` — masking exactly the files that mattered most
  (`identity.key.enc`, `secrets/master.key`). Caught by re-running via
  `podman unshare find`, which has DAC-override across the namespace;
  documented as a correction to the first number, not a quiet edit.

### 5. Follow the investigation to the real root cause, even when it changes the plan

- **The containerd.sock reframing** (§14): the task was "fix the
  containerd.sock permission so the non-root Jenkins container can
  import images." Investigating it surfaced that `jenkins/run.sh`
  mounted a kubeconfig byte-identical to `/etc/rancher/k3s/k3s.yaml` —
  full cluster-admin. Narrowing the socket while that stayed mounted
  would have closed a small door while a much bigger one stayed open.
  The actual fix became scoping the kubeconfig first (a
  `jenkins-deployer` ServiceAccount + Role), with the socket
  permission work explicitly reframed as the secondary item.
- **The sudo path** (§15): rather than assume a scoped-sudo rule for
  the one root-dependent command would work and move on, it was fully
  built (Dockerfile, sudoers.d drop-in, image rebuild, container swap)
  and tested — and found to be structurally impossible under rootless
  Podman (`--userns=keep-id` means container root never maps to real
  host root, confirmed via `podman inspect`'s `UidMap`), not merely
  inconvenient. That negative result, reached by actually building the
  thing rather than reasoning about it in the abstract, is what
  justified the pivot to the group/ACL approach that worked.

## Consequences

- **Slower, and the build logs are long.** Every section above cost
  real time that a "looks correct, ship it" pass wouldn't have. That
  cost is accepted deliberately — every one of these examples is a
  case where the shortcut version would have shipped something subtly
  or completely wrong (a superuser credential mistaken for scoped
  access, a permission grant that silently didn't restrict anything,
  a fix that made the underlying problem worse).
- **Verification artifacts (negative-test output, digest comparisons,
  before/after counts) belong in the build log, not just the final
  state.** A reader should be able to see *how* something was proven,
  not just that it's asserted to work — this is why
  `docs/WAVE2_BUILD_LOG.md` reads the way it does.
- **This does not guarantee correctness going forward** — it's a
  discipline for catching a specific, recurring failure mode (config
  that looks right but isn't exercised for real), not a substitute for
  design review, and it doesn't cover classes of bugs that only appear
  under production load or scale this lab doesn't reproduce.
- Future sessions should hold new infrastructure work — this repo's
  and any other's — to the same five habits, and are expected to cite
  the specific real verification performed (command, output, section)
  rather than describe verification in the abstract.
