# Hermes Agent

[Nous Research Hermes Agent](https://github.com/NousResearch/hermes-agent) runs
in the shared `ai` namespace as one `Deployment` with an s6-overlay supervisor.
The gateway Webapp is served at <https://hermes.teamg.app> behind Pocket ID
OIDC; the OpenAI-compatible API stays cluster-internal. The six profiles
(`default` plus five named profiles) and all eight MCP servers run in this
cluster.

| Item       | Value                                                                                      |
| ---------- | ------------------------------------------------------------------------------------------ |
| Manifests  | [`fluxcd/apps/ai/hermes-agent/`](.)                                                        |
| Workload   | `Deployment/hermes-agent`, 1 replica, `Recreate`, `kubernetes.io/arch: amd64`              |
| Image      | `nousresearch/hermes-agent:v1.1.1-desktop` (Renovate-tracked tag)                          |
| Service    | `ai/hermes-agent`, ClusterIP `8642` (api) and `9120` (webapp)                              |
| Edge       | `hermes-agent` IngressRoute, Traefik `websecure`, host `hermes.teamg.app` → `9120`         |
| Config     | ConfigMap `hermes-agent-config` (`config.yaml`, mounted via `subPath` at `/etc/hermes`)    |
| Secrets    | SOPS Secret `hermes-agent-secret` (`API_SERVER_KEY`, OIDC client id, Whisper and MCP keys) |
| Storage    | PVC `hermes-agent-data`, 20Gi `longhorn`, ReadWriteOnce, `/opt/data`                       |
| Profiles   | `default`, `document-handler`, `financial-planner`, `gym-trainer`, `job-hunt`, `marketplace-seller` |
| Memory     | Hindsight `http://hindsight-api.ai.svc.cluster.local:8888`                                 |
| Auth       | Pocket ID public PKCE client **Hermes Agent**, restricted to the `admin` group             |
| Scheduling | `kubernetes.io/arch: amd64`; currently on `nuc`                                            |

## Architecture

```mermaid
flowchart LR
  browser["Browser"] -->|"HTTPS hermes.teamg.app"| traefik["Traefik websecure"]
  traefik -->|"9120"| webapp["Gateway Webapp + OIDC"]
  api["In-cluster API clients"] -->|"8642 Bearer API_SERVER_KEY"| gateway

  subgraph pod["Pod hermes-agent — s6-overlay"]
    gateway["Gateway + cron scheduler<br/>multiplexes 6 profiles"]
    webapp
    api_proc["OpenAI-compatible API / health"]
  end

  gateway -->|"Hindsight API :8888"| hs["hindsight-api"]
  gateway -->|"MCP HTTP"| mcp["ai/mcp Services"]
  gateway -->|"model calls"| ocgo["OpenCode Go"]
  gateway -->|"read/write"| pvc[("PVC hermes-agent-data 20Gi")]
  webapp -->|"OIDC"| pid["Pocket ID id.teamg.app"]
```

One gateway process serves every profile with its own config, secrets, state
and cron scheduler. The gateway exposes the Webapp on `9120` and the
OpenAI-compatible API/health endpoint on `8642`. The API port is deliberately
**not** published through Traefik.

## Configuration

Hermes reads two config files:

- `/opt/data/config.yaml` and `/opt/data/profiles/<name>/config.yaml` — profile
  configs on the PVC, migrated from the workstation.
- `/etc/hermes/config.yaml` — the managed layer from the ConfigMap. It pins
  **only cluster-global settings**:

```yaml
terminal:
  backend: local

webapp:
  enabled: true
  host: 0.0.0.0
  port: 9120
  public_url: https://hermes.teamg.app

dashboard:
  trusted_proxies:
    - 10.244.0.0/16
  oauth:
    provider: self-hosted
    self_hosted:
      issuer: https://id.teamg.app

database:
  journal_mode: wal
```

The managed layer deliberately does **not** override `model`, `providers`,
`mcp_servers`, `memory`, `plugins`, `hooks`, `browser` or profile tool meanings.
Those stay on the PVC per profile. The ConfigMap key must be literally
`config.yaml` and is mounted as a single file via `subPath`; mounting the whole
`/etc/hermes` directory would shadow the image's Chromium paths and provenance
files.

`workingDir: /opt/data` keeps profile `terminal.cwd: "."` anchored to the
Hermes home.

## Profiles and profile-scoped services

| Profile              | Model / provider                                     | Hindsight bank               | MCP servers                          | Cron jobs |
| -------------------- | ---------------------------------------------------- | ---------------------------- | ------------------------------------ | --------- |
| `default` (root)     | `deepseek-v4.1-flash` / `opencode-go`                | `hermes-default` (+ shared)  | `mealie`                             | 3 active  |
| `document-handler`   | `deepseek-v4.1-flash` / `opencode-go`                | `hermes-document-handler` (+ shared) | `paperless`                  | none      |
| `financial-planner`  | `deepseek-v4.1-flash` / `opencode-go`                | **no memory provider**       | `actual` (read/write/import)         | 1 active  |
| `gym-trainer`        | `deepseek-v4.1-flash` / `opencode-go`                | `hermes-gym-trainer` (+ shared) | `mealie`, `wger`                  | none      |
| `job-hunt`           | `deepseek-v4.1-flash` / `opencode-go`, explicit `base_url`/`chat_completions` | `hermes-job-hunt` (+ shared) | `linkedin`; empty `gitea: {}` and `kubernetes: {}` intentionally preserved | 4 active |
| `marketplace-seller` | `deepseek-v4.1-flash` / `opencode-go`                | `hermes-marketplace-seller` (+ shared) | none                        | 2 active  |

All profiles use `https://opencode.ai/zen/go/v1` through the `opencode-go`
provider. `financial-planner` intentionally has no `memory` provider. All five
memory profiles read `http://hindsight-api.ai.svc.cluster.local:8888`; shared
bank recall is `hermes-shared`.

### MCP endpoint mapping

Consumers inside the cluster use the Services directly; public Traefik hosts are
not used by Hermes.

| MCP server   | In-cluster endpoint                                        | Client auth                        | Public exposure                                             |
| ------------ | ---------------------------------------------------------- | ---------------------------------- | ----------------------------------------------------------- |
| `mealie`     | `http://mealie-mcp.ai.svc.cluster.local:8000/mcp`          | Server holds Mealie token          | none                                                        |
| `paperless`  | `http://paperless-mcp.ai.svc.cluster.local:3001/mcp`       | `Bearer ${PAPERLESS_MCP_TOKEN}`    | none                                                        |
| `actual`     | `http://actual-mcp.ai.svc.cluster.local:3600/http`         | `Bearer ${ACTUAL_MCP_TOKEN}`       | none                                                        |
| `wger`       | `http://wger-mcp.ai.svc.cluster.local:8765/mcp`            | `Bearer ${WGER_MCP_TOKEN}`         | none                                                        |
| `linkedin`   | `http://linkedin-mcp.ai.svc.cluster.local:8080/mcp`        | `Bearer ${LINKEDIN_MCP_TOKEN}`     | none                                                        |
| `gitea`      | `http://gitea-mcp.ai.svc.cluster.local:8080/mcp`           | Server holds Gitea PAT            | `gitea-mcp.teamg.app`, workstation IP `10.13.25.172/32` only |
| `kubernetes` | `http://kubernetes-mcp.ai.svc.cluster.local:8080/mcp`      | Pod ServiceAccount, cluster-admin | `k8s-mcp.teamg.app`, workstation IP `10.13.25.172/32` only  |
| `garage`     | `http://garage-mcp.ai.svc.cluster.local:8000/mcp`          | Server holds Garage admin token    | `garage-mcp.teamg.app`, BasicAuth middleware               |

Only the profiles listed above configure MCP servers. `job-hunt` retains its
empty `gitea` and `kubernetes` maps exactly as on the workstation (the missing
`command` startup warnings are expected). `marketplace-seller` has no MCP
servers. `mealie`, `paperless`, `actual`, `wger` and `linkedin` are
cluster-internal only.

## Secret model and rotation

`hermes-agent-secret` (SOPS `secrets/enc.env`) holds:

- `API_SERVER_KEY` — bearer token for the `8642` API and `/health`
- `HERMES_DASHBOARD_OIDC_CLIENT_ID` — Pocket ID public PKCE client ID
- `WHISPER_API_KEY`
- `LINKEDIN_MCP_TOKEN`, `ACTUAL_MCP_TOKEN`, `WGER_MCP_TOKEN`, `PAPERLESS_MCP_TOKEN`
- `OPENCODE_GO_API_KEY`

The Deployment injects every key as an environment variable. Because v1.1.1
multiplexes profiles with a per-profile secret scope, the keys used by a
profile's model provider or MCP headers must also exist in that profile's
`.env` on the PVC (the migration restored the values that existed on the
workstation: `OPENCODE_GO_API_KEY` in all homes and the matching MCP token(s) in
each profile). `HERMES_DASHBOARD_SESSION_TOKEN` was intentionally removed from
all `.env` files; browser auth is OIDC only. To rotate a credential:

1. Update the matching key in `fluxcd/apps/ai/hermes-agent/secrets/enc.env`
   with `sops`. For MCP servers also update the server's own `secrets/enc.env`
   so client and server tokens stay equal.
2. Update the corresponding line in the affected profile `.env` file(s) on the
   PVC (`/opt/data/profiles/<profile>/.env`, or `/opt/data/.env` for root).
3. `flux reconcile kustomization apps --with-source` and delete the pod to
   roll it. Pods use `Recreate`, so the RWO volume is released first.

`HERMES_DISABLE_LAZY_INSTALLS=1` is set on the Deployment. The v1.1.1 image
otherwise auto-installs new catalog default plugins (`qqbot`, `weixin`, etc.)
into every home on boot; disabling lazy installs keeps the original per-profile
plugin sets (`hermes-mobile-app-connector`, `hindsight`, plus root's
`disk-cleanup`) unchanged. If you deliberately want a new default plugin, install
it explicitly rather than removing this guard.

## Migration provenance

- The local `~/.hermes` was backed up with the official
  `hermes backup --routines-paused` (1.2 GB ZIP,
  `~/hermes-migration/hermes-backup-20261227.zip`, retained as rollback).
  Local `~/.hermes` itself is untouched and the workstation gateway is stopped
  and disabled.
- `hermes import --force` restored the tree onto the PVC as UID/GID `10000`.
  SQLite integrity checks pass for root and all profiles; session/message counts
  match the source (`18117`/`282`, `139`/`2`, `1638`/`15`, `10385`/`216`,
  `3421`/`34`, `0`/`1`).
- `~/hermes-projects` (5.0 GiB, 177 files) was copied to
  `/opt/data/hermes-projects`.
- Paths were rewritten from `/home/gpenda/.hermes` → `/opt/data` and
  `/home/gpenda/hermes-projects` → `/opt/data/hermes-projects` in configs,
  cron prompts, skills, workspace/job-search files, memories, project files,
  session metadata and operational SQLite columns. Historical transcripts,
  logs, cron outputs and backups were left untouched.
- Profile cleanup: `phone-harness` removed from plugin lists/metadata/toolsets
  and directories deleted; LM Studio `providers.remote` removed; dangling
  `vault.bitwarden` blocks removed; `--password-store=kwallet6` removed from
  browser args; browser-profile and Playwright profile data excluded (sign in
  again in browser tools).
- Cron jobs were imported paused and resumed after verification; all 10 are
  active again with their original schedules (default 3, `financial-planner` 1,
  `job-hunt` 4, `marketplace-seller` 2).
- The workstation local MCP compose stack and local Hindsight container are
  stopped and retained as rollback.

## Operations

```sh
flux get kustomizations apps
kubectl -n ai get deploy,pod,pvc,svc,ingressroute
kubectl -n ai logs deploy/hermes-agent
```

Verify the agent stack:

```sh
# API health and version (cluster-internal)
kubectl -n ai exec deploy/hermes-agent -- curl -fsS http://127.0.0.1:8642/health
kubectl -n ai exec deploy/hermes-agent -- curl -fsS http://127.0.0.1:8642/v1/models \
  -H "Authorization: Bearer $API_SERVER_KEY"

# Webapp / sign-in status
kubectl -n ai exec deploy/hermes-agent -- curl -fsS http://127.0.0.1:9120/api/status
```

Profile and MCP checks:

```sh
kubectl -n ai exec deploy/hermes-agent -- hermes -p document-handler mcp list
kubectl -n ai exec deploy/hermes-agent -- hermes -p financial-planner mcp test actual
kubectl -n ai exec deploy/hermes-agent -- hermes -p job-hunt cron list
kubectl -n ai exec deploy/hermes-agent -- hermes -p marketplace-seller cron status
```

Logs are also per-profile under `/opt/data/logs/gateways/<profile>/current` and
`/opt/data/profiles/<profile>/logs/`. The host gateway PID serves all six
profiles.

Open the Webapp at <https://hermes.teamg.app>; Pocket ID redirects back to
`https://hermes.teamg.app/auth/callback`. Only members of the Pocket ID
`admin` group can sign in. If recreating the client in Pocket ID, create a
public PKCE client named `Hermes Agent` with that exact callback URL and restrict
it to the `admin` group; then update `HERMES_DASHBOARD_OIDC_CLIENT_ID` in
`secrets/enc.env` and reconcile.

### Upgrade and rollback

1. Read the upstream changelog for state/config migrations.
2. Take a manual Longhorn snapshot if needed. The Deployment uses `Recreate`
   and one replica; scaling to zero is safe.
3. Update the image tag in `deploy.yml`, commit, and reconcile:

   ```sh
   flux reconcile kustomization apps --with-source
   kubectl -n ai rollout status deploy/hermes-agent
   ```

Rollback is reverting the tag commit and reconciling. The PVC has
`kustomize.toolkit.fluxcd.io/ssa: IfNotPresent` and Longhorn reclaim policy
`Retain`; the data volume survives Kustomization pruning. Longhorn's `default`
recurring job group backs it up every 4 hours to Garage.

## Known limitations

- One replica and `Recreate` mean every upgrade is a short outage; two replicas
  would corrupt SQLite.
- Root container under baseline Pod Security is intentional (the image
  entrypoint must chown `/opt/data` then drop to UID 10000). `restricted` audit
  and warn levels flag it.
- No NetworkPolicy yet; the agent needs broad outbound access.
- Browser profiles are intentionally not migrated; re-authenticate manually.
- `job-hunt`'s empty `gitea`/`kubernetes` MCP entries log a harmless
  connection warning; they are intentionally not wired.
- The root hook approval file applies to root; named-profile hooks log a
  pre-existing "not allowlisted" warning and are skipped. The vault Bitwarden
  integration is removed because it pointed at the workstation binary.
- Historical logs, cron outputs, config backups and `.curator_ledger.jsonl`
  still contain `/home/gpenda` strings; only operational paths were rewritten.
- The v1.1.1 image is newer than the workstation's v1.1.0; minor config schema
  migrations are applied by Hermes on load and the imported profiles were
  verified with `mcp test`, `cron list` and API health checks.

## References

- Upstream repository: <https://github.com/NousResearch/hermes-agent>
- Docker guide: <https://hermes-agent.nousresearch.com/docs/user-guide/docker>
- Webapp auth: <https://hermes-agent.nousresearch.com/docs/user-guide/features/webapp-auth>
- Related: [Hindsight](../hindsight/README.md), [MCP workloads](../mcp/)
