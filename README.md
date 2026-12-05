# homelab-gitops

Monorepo consolidating the homelab GitOps configuration and Talos Linux node
provisioning that were previously kept in separate repositories
(`gpenda/fluxcd` and `gpenda/talos-linux`).

Everything the cluster runs is declared here and reconciled by Flux. There is no
application code, package manager or test suite — "build" means render manifests
and "test" means dry-run apply.

Cluster `teamg`: control plane `rpi5`, workers `hedy` and `beast`, endpoint
`k8s.essome.internal`.

## Layout

| Path                             | Description                                                                                             |
| -------------------------------- | ------------------------------------------------------------------------------------------------------- |
| [`fluxcd/`](fluxcd)              | Flux GitOps configuration: `apps`, `infrastructure` (controllers, configs, iam, monitoring), `cluster`. |
| [`talos/`](talos)                | Talos machine configuration for the `home` cluster (extensions, patches, secrets).                      |
| [`terraform/`](terraform)        | Talos schematic and node modules, plus the `talos-clusters/home` root module. Proxmox is no longer used; `beast` is bare metal. |
| Per-app guides                   | Operational `README.md` files next to each workload's manifests under [`fluxcd/`](fluxcd).              |
| [`.gitea/`](.gitea)              | Gitea Actions workflows (YAML lint and container-image upgrades) plus a composite action.               |
| [`renovate.json`](renovate.json) | Renovate configuration covering both Flux and Talos dependencies.                                       |
| [`.sops.yaml`](.sops.yaml)       | SOPS/age creation rules for all encrypted content (`fluxcd/` and `talos/`).                             |
| [`.yamllint.yml`](.yamllint.yml) | YAML lint rules; encrypted and generated YAML is excluded.                                             |
| [`.pre-commit-config.yaml`](.pre-commit-config.yaml) | Pre-commit hook that runs yamllint on staged YAML files.                            |
| [`AGENTS.md`](AGENTS.md)         | Working agreements for agents and contributors (validation commands, YAML rules, patch ordering).       |

## Reconciliation

- The Flux `GitRepository` `flux-system` points at this repository
  (`ssh://git@truenas.essome.internal:30009/gpenda/homelab-gitops.git`, branch `main`,
  1h interval), and the `flux-system` Kustomization reconciles from
  [`fluxcd/cluster`](fluxcd/cluster).
- [`apps.yml`](fluxcd/cluster/apps.yml) declares `apps` (path `./fluxcd/apps`)
  and `truecharts-apps` (path `./fluxcd/apps/truecharts`); both depend on
  `infra-configs` and decrypt SOPS secrets with the `sops-age` secret.
- Workloads live in their own namespaces; HelmReleases are created in
  `flux-system` and select the workload namespace with `targetNamespace`.

## TrueNAS

`truenas.essome.internal` (SSH alias `ts`, user `gpenda`) is external to Flux. TrueNAS
owns the host and its Docker-backed Apps; this repository only owns the Traefik
routing that exposes them, in
[`fluxcd/infrastructure/configs/traefik/`](fluxcd/infrastructure/configs/traefik/).
There are no manifests for the apps below — change them in the TrueNAS UI or
over SSH with `midclt` (for example `ssh ts 'midclt call app.query'`). See
[`garage-mcp`](fluxcd/apps/ai/mcp/garage/README.md) and
[`opencloud`](fluxcd/apps/opencloud/README.md) for the apps that also run in the cluster.

### System

- TrueNAS SCALE **25.10.7** on Debian 12, kernel `6.12.105-production+truenas`,
  hostname `truenas`, timezone `Pacific/Auckland`.
- Boot environments on `boot-pool/ROOT`: `25.04.2.6`, `25.10.1`, `25.10.6`,
  `25.10.7` (active). Keep the last 2–3 for rollback.
- Services enabled: SMB (`cifs`), NFS, SSH. Disabled: FTP, iSCSI, SNMP, UPS,
  NVMe-oF.
- Local identity: `gpenda` uid/gid `3000` (FULL_ADMIN), `public` gid `3001`.
  Apps run as uid/gid `568` (the unprivileged TrueNAS `apps` user), except
  Gitea which runs as `1000`. There are no other local users above uid 1000.

### Apps

Seven TrueNAS Apps are installed; six are running. Versions are
`chart_version (upstream_version)`.

| App                | State   | Version                  | Ports                                        | Reached via                                     | uid:gid |
| ------------------ | ------- | ------------------------ | -------------------------------------------- | ----------------------------------------------- | ------- |
| `garage`           | RUNNING | 1.2.20 (v2.6.0)          | 30186 UI, 30187 RPC, 30188 S3, 30189 S3-web, 30190 admin | `garage.teamg.app` → 30186              | 568:568 |
| `qbittorrent`      | RUNNING | 1.4.24 (5.3.1)           | 30024 web, 51413 TCP/UDP (BitTorrent)        | `qbit.teamg.app` → 30024                        | 568:568 |
| `jellyfin`         | RUNNING | 1.3.26 (12.4)            | 30013 web, 30014 HTTPS, 7359/udp discovery   | `jellyfin.teamg.app` → 30013                    | 568:568 |
| `gitea`            | RUNNING | 1.6.61 (28.4.0-rootless) | 30008 web, 30009 SSH                         | `git.teamg.app` → 30008; Git origin over 30009  | 1000:1000 |
| `gitea-act-runner` | RUNNING | 1.2.23 (6.0.1)           | none (outbound only)                         | —                                               | 568:568 |
| `netbootxyz`       | RUNNING | 1.3.18 (0.7.6-nbxyz28)   | 31010 HTTP, 31011 assets, host network       | —                                               | 568:568 |
| `opencloud`        | STOPPED | 1.2.64 (9.2.0)           | 30259 web, 30268 metrics                     | `cloud.teamg.app` (k8s replacement)             | 568:568 |

App-specific notes:

- **`garage`** — S3-compatible object store plus web UI. The MCP uses the
  **Admin API on 30190**, not the S3 port 30188 or UI port 30186. Config and
  metadata are on the `fast` pool
  (`/mnt/fast/app-volumes/garage/{config,meta,snapshots}`), bucket data on
  `/mnt/media/apps/garage`. See [`garage-mcp`](fluxcd/apps/ai/mcp/garage/README.md).
- **`qbittorrent`** — config on `/mnt/fast/app-volumes/qbittorent` (note the
  misspelling in the actual path), downloads at `/mnt/media/downloads`, with
  additional torrent directories under
  `/mnt/media/{books,movies,shows}/torrents` and `/mnt/media/games`.
- **`jellyfin`** — media from `/mnt/media/{anime,movies,shows}`; config and
  transcode cache on `/mnt/fast/app-volumes/jellyfin`. The updater env has a
  commented `# EXCLUDE_APPS=jellyfin` example for pinning it; it is not active.
- **`gitea`** — rootless Gitea with a `postgres:18.7-trixie` sidecar. Config,
  data and PostgreSQL data live under `/mnt/fast/app-volumes/gitea/`. This is
  the Git origin for Flux, described under [Reconciliation](#reconciliation).
- **`gitea-act-runner`** — Gitea Actions runner, no inbound ports; its `data`
  directory is an ix-volume at
  `/mnt/.ix-apps/app_mounts/gitea-act-runner/data`. It serves the workflows in
  [`.gitea/`](.gitea/).
- **`netbootxyz`** — PXE/netboot service using host networking; `assets` and
  `config` are ix-volumes under `/mnt/.ix-apps/app_mounts/netbootxyz/`.
- **`opencloud`** — installed but stopped. Its data (`/mnt/media/opencloud`)
  was copied to the Kubernetes deployment; see
  [`opencloud`](fluxcd/apps/opencloud/README.md).

### Storage

| Pool        | Size  | Allocated | Free  | Health |
| ----------- | ----- | --------- | ----- | ------ |
| `media`     | 50.9T | 20.9T     | 30.0T | ONLINE |
| `backups`   | 16.4T | 5.19T     | 11.2T | ONLINE |
| `fast`      | 472G  | 154G      | 318G  | ONLINE |
| `boot-pool` | 118G  | 15.2G     | 103G  | ONLINE |

Notable datasets:

- `media/` — `books`, `movies`, `shows`, `anime`, `downloads`, `games`,
  `archive` (incl. `football`), `immich`, `longhorn/production`, `opencloud`,
  `apps/garage`.
- `fast/app-volumes/` — app config/cache for `garage`, `gitea`, `jellyfin`,
  `nextcloud`, `opencloud`, `qbittorent`; Docker images and `ix-apps` app mounts
  also live on this pool.
- `backups/important/` — `fast`, `media` (incl. `immich`, `longhorn`,
  `opencloud`), `talos`; plus `backups/nextcloud`.

### Shares

NFS exports (all read-write, `maproot_user=root`, no host/network restrictions):

| Path                             | Comment   |
| -------------------------------- | --------- |
| `/mnt/media/books`               | Books     |
| `/mnt/media/immich`              | Immich    |
| `/mnt/media/longhorn/production` | Longhorn  |
| `/mnt/media/games`               | Games     |
| `/mnt/media/downloads`           | Downloads |
| `/mnt/media/archive`             | Archive   |
| `/mnt/media/anime`               | Anime     |
| `/mnt/media/movies`              | Movies    |
| `/mnt/media/shows`               | TV Shows  |
| `/mnt/media/archive/football`    | Football  |
| `/mnt/fast/app-volumes/jellyfin` | —         |

SMB shares: `Downloads`, `Games`, `Archive`, `Football` — respectively
`/mnt/media/downloads`, `/mnt/media/games`, `/mnt/media/archive`,
`/mnt/media/archive/football`.

### Snapshots and replication

Snapshot tasks run daily at 00:00 with naming schema `daily-%Y-%m-%d_%H-%M`:

| Dataset           | Retention                                    | Recursive |
| ----------------- | -------------------------------------------- | --------- |
| `media/archive`   | 2 weeks, 3 months                            | yes       |
| `media/immich`    | 2 weeks, 3 months                            | yes       |
| `media/nextcloud` | 2 weeks                                      | yes       |
| `media/opencloud` | 2 weeks (non-recursive), 3 months (recursive) | mixed     |
| `media/longhorn`  | 2 weeks, 3 months                            | yes       |
| `fast`            | 2 weeks, 3 months                            | yes       |

Replication tasks (all enabled, PUSH):

| Name               | Source                                                                            | Target               |
| ------------------ | --------------------------------------------------------------------------------- | -------------------- |
| `immich - remote`  | `media/immich`                                                                    | `storage/guy/immich` |
| `Football Matches` | `media/archive/football`                                                          | `storage/guy/football` |
| `Important`        | `media/archive`, `media/immich`, `media/opencloud`, `media/longhorn`, `fast`      | `backups/important`  |
| `one off`          | `fast`, `media/apps`, `media/archive`, `media/immich`, `media/longhorn`, `media/opencloud` | `backups/important`  |

### Scheduled maintenance

- NAS-local root crons: SMART **SHORT** weekly on Sundays at 00:00 and SMART
  **LONG** monthly on the 1st at 01:00, over four disks. The `midclt call
  update.run` system auto-update cron has been deleted, so nothing schedules
  TrueNAS updates on the host itself.
- Kubernetes CronJobs `truenas-auto-update-home` and `truenas-auto-update-laval`
  run `30 2 * * 1-5` with per-host overlays and are the only update path; both
  are currently **suspended** (`suspend: true` in the base manifest). The
  encrypted env has a commented `EXCLUDE_APPS` example.

### GitOps boundary

Only the Traefik objects in
[`fluxcd/infrastructure/configs/traefik/`](fluxcd/infrastructure/configs/traefik/)
are GitOps-managed: an `ExternalName` service `truenas` → `truenas.essome.internal`
and IngressRoutes `garage` (30186), `gitea` (`git.teamg.app` → 30008),
`jellyfin` (30013), `qbit` (`qbit.teamg.app` → 30024) and `truenas`
(`nas.teamg.app` → 443, the NAS UI). All use the `websecure` entryPoint with
the wildcard cert and no `tls:` block.

### MCP access

`opencode.json` wires a local `truenas` MCP server using the official
[`truenas/truenas-mcp`](https://github.com/truenas/truenas-mcp) binary at
`/home/linuxbrew/.linuxbrew/bin/truenas-mcp`. It is **write-capable**: no
`--read-only` flag or `TRUENAS_MCP_READ_ONLY` is set, so app lifecycle,
snapshots, replication runs, updates and maintenance tools are available.
Destructive tools return a preview plus a single-use confirmation token valid
for five minutes; `--require-human-confirm` and `--deny-tools` can tighten this
if needed.

The API key is owned by `gpenda` (FULL_ADMIN), was minted over SSH with
`midclt call api_key.create`, and is stored outside the repository at
`~/.config/truenas/api-key` with mode `0600`. To rotate it: revoke the
`opencode-mcp` key on the NAS, mint a new one, and overwrite that file. The
WebSocket connection uses `wss://truenas.essome.internal/api/current` and
verifies TLS against the system CA store (`CN=TeamG CA`), so no TLS override
is needed. The UI certificate is issued by the TeamG CA via Infisical (SANs
`truenas`, `truenas.essome.internal`, `10.25.25.10`); to renew it, create a
CSR on the NAS and have Infisical sign it so the private key never leaves the
NAS.

## Applications

| Group                                  | Contents                                                                         |
| -------------------------------------- | -------------------------------------------------------------------------------- |
| [`ai`](fluxcd/apps/ai)                 | `llama.cpp`, `whisper`, `hermes-agent`, `searxng`, and MCP servers `actual-mcp`, `garage-mcp`, `gitea-mcp`, `kubernetes-mcp`, `linkedin-mcp`, `mealie-mcp`, `paperless-mcp`, `tandoor-mcp`, `wger-mcp`. |
| `calibre-web`                          | Calibre-Web NextGen ebook library at `books.teamg.app`; library on TrueNAS.      |
| [`comms`](fluxcd/apps/comms)           | `waha` (WhatsApp HTTP API, linked device).                                       |
| `mealie`                               | Mealie recipe manager.                                                           |
| `opencloud`                            | OpenCloud file management and collaboration, at `cloud.teamg.app`.               |
| [`razzia`](fluxcd/apps/razzia)         | Razzia quiz app at `razzia.teamg.app`; deployed with `replicas: 0` (dormant).       |
| `truenas-auto-update`                  | Scheduled TrueNAS updater, per-host overlays.                                    |
| `unifi-os-server`                      | UniFi OS Server.                                                                 |
| [`truecharts`](fluxcd/apps/truecharts) | TrueCharts HelmReleases (`global-values` plus `<app>-values`).                   |

Operational guides live next to the workload manifests they describe:
[`calibre-web`](fluxcd/apps/calibre-web/README.md),
[`garage-mcp`](fluxcd/apps/ai/mcp/garage/README.md),
[`hermes-agent`](fluxcd/apps/ai/hermes-agent/README.md),
[`linkedin-mcp`](fluxcd/apps/ai/mcp/linkedin-mcp/README.md),
[`llama.cpp`](fluxcd/apps/ai/llama.cpp/README.md),
[`opencloud`](fluxcd/apps/opencloud/README.md),
[`paperless-ngx`](fluxcd/apps/truecharts/paperless-ngx/README.md),
[`postgres`](fluxcd/apps/truecharts/postgres/README.md),
[`searxng`](fluxcd/apps/ai/searxng/README.md),
[`tandoor`](fluxcd/apps/truecharts/tandoor-recipes/README.md),
[`tandoor-mcp`](fluxcd/apps/ai/mcp/tandoor-mcp/README.md),
[`waha`](fluxcd/apps/comms/waha/README.md),
[`whisper`](fluxcd/apps/ai/whisper/README.md),
[`wger`](fluxcd/apps/ai/mcp/wger-mcp/README.md),
[`windows-exporter`](fluxcd/infrastructure/monitoring/kube-prometheus-stack/README.md).

## Validation

Render a directory and dry-run the result before committing:

```sh
kustomize build fluxcd/apps/<group>/<app> > /tmp/out.yml
kubectl apply --dry-run=client -f /tmp/out.yml
```

Lint all YAML with the rules in [`.yamllint.yml`](.yamllint.yml):

```sh
yamllint .
```

To run the same check automatically on staged files, install the
[pre-commit](https://pre-commit.com) hook once:

```sh
pre-commit install
pre-commit run --all-files
```

SOPS-encrypted `*.enc.yml` files are excluded from linting: re-encrypting them
strips the required `---` document marker, and SOPS/Flux already parse them.

## Secrets

- Plaintext secrets are never committed. `secrets/enc.env` is SOPS-encrypted and
  consumed by `secretGenerator`; Flux decrypts with the `sops-age` secret.
- The root [`.sops.yaml`](.sops.yaml) is the only SOPS config and uses
  path-specific `creation_rules`. A new secret path fails with
  `no matching creation rules` until a rule is added.
- Talos secrets are covered by the same file
  (`^talos/clusters/home/secrets\.yml$`). `sops` matches the path relative to
  the config file, so it works from the repo root or from
  `talos/clusters/home`.

## Notes

- Both projects retain their original commit history (imported with `git subtree`).
- [`talos/clusters/home/README.md`](talos/clusters/home/README.md) documents the
  manual `talosctl` patch workflow used for every node. `beast` is bare metal,
  installed via its `UnattendedInstallConfig` and the Talos metal installer.
  [`terraform/`](terraform) still contains the legacy Proxmox VM provisioning
  (module and root module wiring); Proxmox is no longer in use. Keep the patch
  files and any Terraform node configuration in sync when node configuration
  changes.
- `.flux-preview/` is gitignored and holds branch-tracking preview
  `GitRepository`/`Kustomization` objects.
