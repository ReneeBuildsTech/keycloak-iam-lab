-- Wave 2: scoped, read-only Postgres role for Grafana's SQL datasource.
--
-- Replaces Grafana's prior use of the shared `keycloak` role (the same
-- user Keycloak itself connects as — confirmed live to be a full
-- superuser with CREATEROLE/CREATEDB, per POSTGRES_USER's default
-- bootstrap privileges in the official postgres image). Grafana only
-- ever needs SELECT on the specific tables its dashboard panels query
-- directly — confirmed against k8s/grafana/dashboard.json's actual
-- panel `rawSql`, not guessed: `user_entity` and `credential` (TOTP
-- Enrollment Progress panel), and `admin_event_entity` (Admin Actions
-- panel). The third panel (Auth Failures) uses the Prometheus
-- datasource, not SQL, so it needs no grant here.
--
-- Run this against the `keycloak` database as the `keycloak` role (or
-- any role with GRANT authority) after Postgres is up, before applying
-- the grafana-datasources Secret. Password substituted via `envsubst`
-- (PG_GRAFANA_PASSWORD from k8s/secrets.env) — see k8s/README.md's
-- reproduction steps.
CREATE ROLE grafana_readonly WITH LOGIN PASSWORD '${PG_GRAFANA_PASSWORD}';
GRANT CONNECT ON DATABASE keycloak TO grafana_readonly;
GRANT USAGE ON SCHEMA public TO grafana_readonly;
GRANT SELECT ON public.user_entity, public.credential, public.admin_event_entity TO grafana_readonly;
-- Deliberately NOT `GRANT SELECT ON ALL TABLES IN SCHEMA public` and NOT
-- `ALTER DEFAULT PRIVILEGES ... GRANT SELECT ON TABLES` — scoped to
-- exactly the tables today's panels use. If a future panel needs a new
-- table, that's a deliberate follow-up grant, not an implicit one.
