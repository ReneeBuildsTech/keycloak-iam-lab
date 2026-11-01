# Wave 1: K8s + Prometheus + Grafana foundation

Built against the **fintech-lab-rehearsal** realm (disposable) on a fresh
k3s cluster, on the same VM that runs the original Podman-based lab. The
Podman-based `keycloak`/`kc-postgres` containers and the live `fintech-lab`
realm are untouched — this is a parallel, throwaway environment.

## Layout

```
k8s/
├── 00-namespace.yaml              # `keycloak` namespace — hosts everything below
├── secrets.env.example            # template — copy to secrets.env (gitignored), same pattern as .env
├── postgres/
│   ├── statefulset.yaml           # Postgres 16, hand-rolled StatefulSet (see file header for tradeoff)
│   └── grafana-readonly-role.sql  # scoped read-only role for Grafana's SQL datasource
├── keycloak/
│   ├── keycloak-cr.yaml           # Keycloak Operator custom resource
│   ├── network-policy.yaml        # Wave 2: Keycloak NetworkPolicy
│   ├── rbac.yaml                  # Wave 2: dedicated ServiceAccount + RBAC for the Keycloak pod
│   └── toolbox-pod.yaml           # scratch pod for running scripts/*.py in-cluster
├── prometheus/                    # static scrape of Keycloak's /metrics, plus alert rules
├── grafana/                       # dashboards + datasources (Prometheus + Postgres)
├── kube-state-metrics/            # Wave 2: shared cluster-wide metrics
└── alertmanager/                  # Wave 2: alert routing to SNS
```

## Reproducing this from scratch

```bash
# 1. Namespace + secrets
cp k8s/secrets.env.example k8s/secrets.env   # fill in real passwords
set -a; source k8s/secrets.env; set +a
kubectl apply -f k8s/00-namespace.yaml
kubectl create secret generic postgres-credentials -n keycloak \
  --from-literal=POSTGRES_USER="$PG_USER" \
  --from-literal=POSTGRES_PASSWORD="$PG_PASSWORD" \
  --from-literal=POSTGRES_DB="$PG_DB"
kubectl create secret generic keycloak-admin-credentials -n keycloak \
  --from-literal=username="$KC_ADMIN_USER" --from-literal=password="$KC_ADMIN_PASSWORD"
kubectl create secret tls keycloak-tls -n keycloak \
  --cert=certs/keycloak.crt --key=certs/keycloak.key

# 2. Postgres
kubectl apply -f k8s/postgres/statefulset.yaml

# 3. Keycloak Operator (pinned to the same 26.2.4 tag as the image below —
#    at this tag the repo ships plain manifests, not a kustomize overlay)
kubectl apply -f https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/26.2.4/kubernetes/keycloaks.k8s.keycloak.org-v1.yml
kubectl apply -f https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/26.2.4/kubernetes/keycloakrealmimports.k8s.keycloak.org-v1.yml
kubectl apply -f https://raw.githubusercontent.com/keycloak/keycloak-k8s-resources/26.2.4/kubernetes/kubernetes.yml -n keycloak
kubectl apply -f k8s/keycloak/keycloak-cr.yaml

# 4. Prometheus + Grafana
# Wave 2: kube-state-metrics and Alertmanager are shared cluster-wide
# infra (also scraped/used by grc-access-ai's Prometheus cross-namespace)
# — deploy before Prometheus itself so its alerting/rule_files config has
# somewhere real to point at from first boot. See k8s/kube-state-metrics/,
# k8s/alertmanager/, and the Wave 2 build log for why these live here and
# not duplicated per-namespace.
kubectl apply -f k8s/kube-state-metrics/deployment.yaml
kubectl create secret generic alertmanager-aws-credentials -n keycloak \
  --from-literal=AWS_ACCESS_KEY_ID="$AWS_ACCESS_KEY_ID" \
  --from-literal=AWS_SECRET_ACCESS_KEY="$AWS_SECRET_ACCESS_KEY" \
  --from-literal=AWS_REGION="$AWS_REGION"
kubectl apply -f k8s/alertmanager/configmap.yaml -f k8s/alertmanager/deployment.yaml -f k8s/alertmanager/network-policy.yaml

kubectl apply -f k8s/prometheus/configmap.yaml -f k8s/prometheus/rules-configmap.yaml -f k8s/prometheus/deployment.yaml
kubectl create configmap kc-scripts --from-file=scripts/ -n keycloak   # used by the toolbox pod

# Wave 2: Grafana's SQL datasource uses a scoped, read-only role
# (grafana_readonly), not the shared keycloak admin credential — create
# it before applying the datasource Secret below. See
# k8s/postgres/grafana-readonly-role.sql for the exact grants and why.
kubectl exec -i -n keycloak postgres-0 -- psql -U keycloak -d keycloak -v ON_ERROR_STOP=1 -f - \
  < <(envsubst < k8s/postgres/grafana-readonly-role.sql)

envsubst < k8s/grafana/datasources.yaml.example > /tmp/grafana-datasources.yaml
kubectl apply -f /tmp/grafana-datasources.yaml
kubectl apply -f k8s/grafana/dashboards-configmap.yaml
kubectl create configmap grafana-dashboards --from-file=dashboard.json=k8s/grafana/dashboard.json -n keycloak
kubectl apply -f k8s/grafana/deployment.yaml

# 5. Provision the realm (in-cluster, proving Service-DNS resolution)
kubectl apply -f k8s/keycloak/toolbox-pod.yaml
kubectl -n keycloak wait --for=condition=Ready pod/kc-toolbox --timeout=90s
kubectl -n keycloak exec kc-toolbox -- python3 -c "
import sys; sys.path.insert(0, '/scripts')
from kc_config import get_admin_client
admin = get_admin_client(realm_name='master')
admin.create_realm(payload={'realm': 'fintech-lab-rehearsal', 'enabled': True})
"
kubectl -n keycloak exec kc-toolbox -- sh -c "cd /scripts && python3 kc_provision.py"
```

## Access model (Ingress deliberately deferred this wave)

- **In-cluster** (Jobs/Pods in the `keycloak` namespace): use the Service
  DNS names directly —
  `https://keycloak-rehearsal-service.keycloak.svc.cluster.local:8443` and
  `postgres.keycloak.svc.cluster.local:5432`. This is what the toolbox pod
  and `kc_provision.py` used above — genuinely proven, not theoretical.
- **From the VM**: `kubectl -n keycloak port-forward svc/keycloak-rehearsal-service 8543:8443`,
  then point `KC_URL` at `https://localhost:8543`. The reused self-signed
  cert's SAN already includes `DNS:localhost`, so this validates cleanly
  with no extra cert work.
- No Traefik Ingress/IngressRoute was set up for Keycloak or Grafana this
  wave — the two patterns above cover admin scripting and the walkthrough.
  Add Ingress when there's an actual need for browser-based access without
  a port-forward (e.g. testing the OIDC/SAML clients from a real browser).

## Design decisions and why

- **Postgres as a StatefulSet, not a Helm chart** — see the comment block
  at the top of `postgres/statefulset.yaml`. Revisit with a chart
  (e.g. bitnami/postgresql) if/when replicas or automated backups are
  in-scope.
- **TLS: reused the existing self-signed cert via a K8s Secret**, not
  cert-manager. Simpler for a first K8s project — no new operator/CRDs to
  reason about, and the existing cert's SAN (`localhost`, `keycloak`,
  `127.0.0.1`) already covers both access patterns above. Revisit with
  cert-manager once there's a real hostname to issue for (e.g. behind an
  Ingress) or automated rotation matters.
- **No Vault/ESO** — plain K8s Secrets, generated from `k8s/secrets.env`
  (gitignored) the same way `.env` already works at the repo root. This
  was an explicit Wave 1 scope decision, not an oversight.
- **Prometheus: standalone Deployment, not kube-prometheus-stack.** The
  VM is memory-constrained (see "Resource headroom" below) — the full
  stack (Alertmanager, node-exporter, kube-state-metrics, its own Grafana)
  would have competed hard with Keycloak/Postgres for the ~2GB of
  available RAM. A single Prometheus with a static scrape target is
  enough for one Keycloak instance.

## Grafana dashboard — a note on data sources per panel

The build instructions said "Prometheus: scrape Keycloak's metrics
endpoint," and that's exactly what happened for the **auth failures**
panel — genuine `keycloak_user_events_total{event="login"}` counter data.

But Keycloak's Prometheus metrics **only cover user events** (login,
logout, credential updates) — confirmed against Keycloak's own docs.
**Admin events are explicitly not exposed as metrics at all**, and TOTP
enrollment progress is a point-in-time state (X of Y users enrolled), not
something a counter can represent well even if it existed. Rather than
fabricate metrics Keycloak doesn't emit, those two panels query Postgres
directly — specifically Keycloak's own `admin_event_entity` and
`credential`/`user_entity` tables (the same ones the Admin Console itself
reads from), via a second Grafana datasource. This needed a second
datasource in Grafana (`grafana/datasources.yaml.example`) that a literal
reading of the instructions wouldn't have produced — flagging this as a
deliberate deviation, not an oversight. All three panels were verified
against live data, including triggering a real failed login to confirm
the auth-failures panel updates end-to-end (Keycloak → Prometheus →
Grafana).

## Known gaps carried forward (found during this build, not fixed — flagging for a decision)

- `kc_provision.py` has never created the realm itself — it assumes the
  realm already exists (`admin.update_realm(...)`, never
  `admin.create_realm(...)`). This wave's realm creation was done as a
  one-off inline snippet against the toolbox pod, documented above, but
  not folded into `kc_provision.py`. Worth adding if new realms get
  created regularly.
- When this build was done, there was no SQL file for the `iam_audit`
  schema in the repo; it existed only in the live Podman Postgres. The
  structure-only `sql/kc_audit_schema.sql` was added afterwards (2026-10-22).
  At that point the rehearsal Postgres did not have this schema, which is
  why the Grafana panels above read Keycloak's own tables instead of
  `iam_audit`. If `iam_audit` is meant to carry over to the K8s
  deployment, apply that file.
- **Found 2026-08-18, still open as of 2026-08-20:** Traefik's backend
  connection to Keycloak fails TLS verification —
  `tls: failed to verify certificate: x509: certificate is valid for
  127.0.0.1, not 10.42.0.2` (Traefik's own logs; the pod IP will differ
  on reschedule). The `keycloak-tls` Secret's cert SAN covers
  `localhost`/`127.0.0.1` but not the pod IP Traefik actually connects
  to, so any request through the real ingress path
  (`https://localhost/...` → Traefik → `keycloak-rehearsal-service:8443`)
  gets a `500` even though the network path itself is fine (see Wave 2
  NetworkPolicy build log, `docs/WAVE2_BUILD_LOG.md` §10.3 — confirmed
  the TLS handshake completes and Traefik returns its own error body,
  not a connection failure). Pre-existing, unrelated to the Wave 2
  NetworkPolicy work that surfaced it during testing. Needs a real fix —
  reissue the cert with a SAN Traefik can actually validate against
  (Service DNS name or a wildcard), or terminate TLS differently at
  Traefik — before it's relied on for a recorded demo.
