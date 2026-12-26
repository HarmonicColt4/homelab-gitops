# homelab-gitops

Monorepo consolidating the homelab GitOps configuration and Talos Linux node
provisioning that were previously kept in separate repositories
(`gpenda/fluxcd` and `gpenda/talos-linux`).

Everything the cluster runs is declared here and reconciled by Flux. There is no
application code, package manager or test suite — "build" means render manifests
and "test" means dry-run apply.

Cluster `teamg`: single-node `nuc` (control plane and worker), endpoint
`k8s.essome.internal`.

## Layout

| Path                             | Description                                                                                             |
| -------------------------------- | ------------------------------------------------------------------------------------------------------- |
| [`fluxcd/`](fluxcd)              | Flux GitOps configuration: `apps`, `infrastructure` (controllers, configs, databases, iam, monitoring), `cluster`. |
| [`talos/`](talos)                | Talos machine configuration for the `home` cluster (extensions, patches, secrets).                      |
| [`terraform/`](terraform)        | Talos schematic and node modules, plus the `talos-clusters/home` root module. Proxmox is no longer used; the root module is reference-only. |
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
  10m interval), and the `flux-system` Kustomization reconciles from
  [`fluxcd/cluster`](fluxcd/cluster).
- [`infrastructure.yml`](fluxcd/cluster/infrastructure.yml) declares the
  infrastructure Kustomizations; `infra-databases` depends on `infra-configs`.
- [`apps.yml`](fluxcd/cluster/apps.yml) declares `apps` (path `./fluxcd/apps`)
  and `truecharts-apps` (path `./fluxcd/apps/truecharts`); both depend on
  `infra-databases` and decrypt SOPS secrets with the `sops-age` secret.
- Workloads live in their own namespaces; HelmReleases are created in
  `flux-system` and select the workload namespace with `targetNamespace`.

## TrueNAS

`truenas.essome.internal` (SSH alias `ts`, user `gpenda`) is external to Flux. TrueNAS
owns the host and its Docker-backed Apps; this repository only owns the Traefik
routing that exposes them, in
[`fluxcd/infrastructure/configs/traefik/`](fluxcd/infrastructure/configs/traefik/).
There are no manifests for the apps below — change them in the TrueNAS UI or
over SSH with `midclt` (for example `ssh ts 'midclt call app.query'`).

### System

- TrueNAS SCALE **25.10.10** on Debian 12, kernel `6.12.122-production+truenas`,
  hostname `truenas`, timezone `Pacific/Auckland`.
- Boot environments on `boot-pool/ROOT`: `25.04.2.6`, `25.10.1`, `25.10.6`,
  `25.10.7`, `25.10.8`, `25.10.9`, `25.10.10` (active). Keep the last 2–3 for
  rollback.
- Services enabled: SMB (`cifs`), NFS, SSH. Disabled: FTP, iSCSI, SNMP, UPS,
  NVMe-oF.
- Local identity: `gpenda` uid/gid `3000` (FULL_ADMIN), `public` gid `3001`.
  Apps run as uid/gid `568` (the unprivileged TrueNAS `apps` user), except
  Gitea which runs as `1000`. There are no other local users above uid 1000.

### Apps

Six TrueNAS Apps are installed, all running. Versions are
`chart_version (upstream_version)`.

| App                | State   | Version                  | Ports                                        | Reached via                                     | uid:gid |
| ------------------ | ------- | ------------------------ | -------------------------------------------- | ----------------------------------------------- | ------- |
| `garage`           | RUNNING | 1.3.1 (v2.6.0)           | 30187 RPC, 30188 S3, 30189 S3-web, 30190 Web UI/admin | `garage.teamg.app` → 30190              | 568:568 |
| `qbittorrent`      | RUNNING | 1.4.25 (5.3.1)           | 30024 web, 51413 TCP/UDP (BitTorrent)        | `qbit.teamg.app` → 30024                        | 568:568 |
| `sabnzbd`          | RUNNING | 1.3.28 (5.2.0)           | 30055 web                                    | `sabnzbd.teamg.app` → 30055                     | 568:568 |
| `gitea`            | RUNNING | 1.6.66 (28.5.0-rootless) | 30008 web, 30009 SSH                         | `git.teamg.app` → 30008; Git origin over 30009  | 1000:1000 |
| `gitea-act-runner` | RUNNING | 1.2.27 (6.2.1)           | none (outbound only)                         | —                                               | 568:568 |
| `netbootxyz`       | RUNNING | 1.3.20 (0.7.6-nbxyz29)   | 31010 HTTP, 31011 assets, host network       | —                                               | 568:568 |

App-specific notes:

- **`garage`** — S3-compatible object store plus web UI. The MCP uses the
  **Admin API on 30190** (which also serves the Web UI at `/ui/`), not the S3
  port 30188. Config and metadata are on the `fast` pool
  (`/mnt/fast/app-volumes/garage/{config,meta,snapshots}`), bucket data on
  `/mnt/media/apps/garage`.
- **`qbittorrent`** — config on `/mnt/fast/app-volumes/qbittorent` (note the
  misspelling in the actual path), downloads at `/mnt/media/downloads`, with
  incomplete torrents kept in `/mnt/media/downloads/incomplete` and additional
  torrent directories under `/mnt/media/{books,movies,shows}/torrents` and
  `/mnt/media/games`. VueTorrent (`/config/vuetorrent`, branch
  `latest-release`) is auto-updated daily at 04:15 by the TrueNAS cron job
  "VueTorrent auto-update (same major only)" via
  `/mnt/fast/app-volumes/vuetorrent-updater/update.py` (log: `update.log`).
  Updates are fast-forward only within the current major (`2.x`); a newer
  major is not applied and sends a one-time Discord notification through the
  TrueNAS Discord alert service. To approve a major update manually, run
  `sudo -u apps git -C /mnt/fast/app-volumes/qbittorent/vuetorrent pull
  --ff-only origin latest-release` as root.
- **`sabnzbd`** — config on `/mnt/fast/app-volumes/sabnzbd`; temporary
  downloads go to `/mnt/media/downloads/incomplete` and the default completed
  folder is `/mnt/media/downloads/Other` (uncategorised/empty-dir categories).
  Categories `shows`/`movies` complete to `/mnt/media/{shows,movies}/usenet`
  (mounted over NFS into Sonarr/Radarr). The Usenet provider is configured in
  the SABnzbd UI, and `host_whitelist` must include `truenas.essome.internal`
  and `sabnzbd.teamg.app`. Used by Sonarr/Radarr/Prowlarr as
  `truenas.essome.internal:30055`.
- **`gitea`** — rootless Gitea with a `postgres:18.7-trixie` sidecar. Config,
  data and PostgreSQL data live under `/mnt/fast/app-volumes/gitea/`. This is
  the Git origin for Flux, described under [Reconciliation](#reconciliation).
- **`gitea-act-runner`** — Gitea Actions runner, no inbound ports; its `data`
  directory is an ix-volume at
  `/mnt/.ix-apps/app_mounts/gitea-act-runner/data`. It serves the workflows in
  [`.gitea/`](.gitea/).
- **`netbootxyz`** — PXE/netboot service using host networking; `assets` and
  `config` are ix-volumes under `/mnt/.ix-apps/app_mounts/netbootxyz/`.

### Storage

| Pool        | Size  | Allocated | Free  | Health |
| ----------- | ----- | --------- | ----- | ------ |
| `media`     | 50.9T | 20.4T     | 30.5T | ONLINE |
| `backups`   | 16.4T | 5.23T     | 11.1T | ONLINE |
| `fast`      | 472G  | 150G      | 322G  | ONLINE |
| `boot-pool` | 118G  | 25.3G     | 92.7G | ONLINE |

Notable datasets:

- `media/` — `books`, `movies`, `shows`, `anime`, `music` (`lossless`,
  `lossy`), `downloads`, `games`, `nextcloud`, `archive` (incl. `football`),
  `immich`, `longhorn` (incl. `production`), `opencloud`, `apps/garage`.
- `fast/app-volumes/` — app config/cache for `garage`, `gitea`, `nextcloud`,
  `qbittorent`, `sabnzbd`, and the legacy Jellyfin rollback dataset; Docker
  images and `ix-apps` app mounts also live on this pool.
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
| `/mnt/fast/app-volumes/jellyfin` | Legacy Jellyfin rollback |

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
- Before updating a TrueNAS host, power off its VMs first. On `tse`
  (`truenas.elessa.internal`, Laval) a running guest (e.g. `win11`) blocks
  shutdown and can leave the host hung at `reboot: machine restart`; recover
  with the PiKVM ATX power cycle (`ssh pikvm`).

### GitOps boundary

Only the Traefik objects in
[`fluxcd/infrastructure/configs/traefik/`](fluxcd/infrastructure/configs/traefik/)
are GitOps-managed: an `ExternalName` service `truenas` → `truenas.essome.internal`
and IngressRoutes `garage` (30190), `gitea` (`git.teamg.app` → 30008),
`qbit` (`qbit.teamg.app` → 30024) and `sabnzbd`
(`sabnzbd.teamg.app` → 30055). All use the
`websecure` entryPoint with the wildcard cert and no `tls:` block.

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
| [`ai`](fluxcd/apps/ai)                 | Hermes Agent (profiles, Webapp/OIDC, cron), its cluster-hosted MCP servers, and Hindsight memory backed by `shared-db`. |
| `bookorbit`                            | BookOrbit ebook library at `books.teamg.app`; writable library on Longhorn.      |
| `mealie`                               | Mealie recipe manager.                                                           |
| `opencloud`                            | OpenCloud file management and collaboration, at `cloud.teamg.app`.               |
| [`razzia`](fluxcd/apps/razzia)         | Razzia quiz app at `razzia.teamg.app`; deployed with `replicas: 0` (dormant).       |
| `truenas-auto-update`                  | Scheduled TrueNAS updater, per-host overlays.                                    |
| `unifi-os-server`                      | UniFi OS Server.                                                                 |
| [`truecharts`](fluxcd/apps/truecharts) | TrueCharts HelmReleases (`global-values` plus `<app>-values`).                   |

Operational guides live next to the workload manifests they describe:
[`jellyfin`](fluxcd/apps/truecharts/jellyfin/README.md),
[`bookorbit`](fluxcd/apps/bookorbit/README.md),
[`hermes-agent`](fluxcd/apps/ai/hermes-agent/README.md),
[`hindsight`](fluxcd/apps/ai/hindsight/README.md),
[`opencloud`](fluxcd/apps/opencloud/README.md),
[`paperless-ngx`](fluxcd/apps/truecharts/paperless-ngx/README.md),
[`postgres`](fluxcd/infrastructure/databases/README.md),
[`talos-backup`](fluxcd/infrastructure/configs/talos-backup/README.md),
[`tinyauth`](fluxcd/infrastructure/iam/tinyauth/README.md),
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
  manual `talosctl` patch workflow used for every node.
  [`terraform/`](terraform) still contains the legacy Proxmox VM provisioning
  (module and root module wiring); Proxmox is no longer in use. Keep the patch
  files and any Terraform node configuration in sync when node configuration
  changes.
- `.flux-preview/` is gitignored and holds branch-tracking preview
  `GitRepository`/`Kustomization` objects.
