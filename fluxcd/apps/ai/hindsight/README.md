# Hindsight

Official [Hindsight](https://github.com/vectorize-io/hindsight) Helm chart
providing the memory backend for Hermes Agent and its profiles.

| Item       | Value                                                                 |
| ---------- | --------------------------------------------------------------------- |
| Manifests  | `fluxcd/apps/ai/hindsight/`                                           |
| Chart      | `oci://ghcr.io/vectorize-io/charts/hindsight` `1.3.3`                 |
| Values     | `values.yml` (ConfigMap `hindsight-values`)                           |
| Release    | `HelmRelease/hindsight` in `flux-system`, target namespace `ai`       |
| Workloads  | `Deployment/hindsight-api` (`8888`), `Deployment/hindsight-control-plane` (`3000`) |
| Database   | `shared-db-rw.postgres.svc.cluster.local:5432/hindsight`, role `hindsight` (`shared-db` CNPG) |
| Secret     | SOPS Secret `hindsight-secret` in `ai` (`postgres-password`, `HINDSIGHT_API_LLM_API_KEY`) |
| LLM        | OpenCode Go (`deepseek-v4.1-flash`)                                   |
| Ingress    | None — both Services are cluster-internal                             |
| Storage    | None; PostgreSQL data lives in the `shared-db` CNPG cluster           |

## Services

- Data API (used by Hermes): `http://hindsight-api.ai.svc.cluster.local:8888`
- Control plane UI (internal only): `http://hindsight-control-plane.ai.svc.cluster.local:3000`

To open the UI locally:

```sh
kubectl -n ai port-forward svc/hindsight-control-plane 3000:3000
```

There is no ingress; both endpoints are unauthenticated and must remain
cluster-internal unless an authenticating proxy/IngressRoute is added.

## Database

The `hindsight` database, role and extensions (`vector`, `pg_trgm`,
`btree_gin`) are declared in `fluxcd/infrastructure/databases/`. CNPG manages
backups through Barman Cloud to Garage `s3://shared-db`; a restore rolls all
`shared-db` apps back together because backup granularity is per cluster.

The chart runs with the API's internal worker (`worker.enabled: false`) and a
stable `HINDSIGHT_API_WORKER_ID=hindsight`, as recommended for a single API
Deployment.

## Upgrades and verification

The chart is pinned to `1.3.3` to match the migrated local Hindsight data
(PostgreSQL 18.7, pgvector 0.8.7). Let Renovate/Flux upgrade the chart after
checking upstream migration notes.

```sh
flux get ks apps
kubectl -n ai get pods,svc
kubectl -n ai port-forward svc/hindsight-api 8888:8888
curl -s http://localhost:8888/health
curl -s http://localhost:8888/health/live
curl -s http://localhost:8888/v1/default/banks
```
