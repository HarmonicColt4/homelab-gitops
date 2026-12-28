# AGENTS.md

This file provides guidance to agents working in this repository.

## What this repo is

GitOps configuration only: no application code, package manager or test suite.
"Build" means render manifests; "test" means dry-run apply. The README is the
user-facing overview; deep operational detail belongs in the workload's own
`README.md`, next to its manifests under `fluxcd/`. The TrueNAS host is not a
Flux workload, so its inventory lives in a section of the root README.

## Validate

```sh
kustomize build --load-restrictor LoadRestrictionsNone <path> > /tmp/out.yml
kubectl apply --dry-run=client -f /tmp/out.yml
yamllint .
```

- `<path>` is an app (`fluxcd/apps/<group>/<app>`, `fluxcd/apps/truecharts/<app>`) or a Flux path (`fluxcd/apps`, `fluxcd/infrastructure/controllers`, ...).
- `--load-restrictor LoadRestrictionsNone` is required because `configurations:` references `fluxcd/kustomizeconfig.yml` from outside the built directory.
- `fluxcd/cluster/` must **not** contain a `kustomization.yaml`; Flux auto-generates one from every YAML in that directory. `kustomize build fluxcd/cluster` therefore fails by design — never "fix" it by adding the file.
- The `flux`, `terraform` and `unifi-mcp` binaries are Homebrew-installed and on `PATH` in every shell (interactive, login, SSH and agent tool shells), so call them by name from a shell. `opencode.json` must use absolute `/home/linuxbrew/.linuxbrew/bin/...` paths for `flux-operator-mcp` and `unifi-mcp`: OpenCode's shared background service starts with a minimal `PATH` (`/usr/local/bin:/usr/bin`). `kubectl`, `talosctl`, `helm`, `sops`, `age` and `yq` come from pacman. `opencode.json` wires the Cloudflare, Flux, Garage, Gitea, Kubernetes, Pocket ID, Talos and UniFi (OS Server and UCG Max) MCP servers (plus browse and Infisical).
- `yamllint` is configured by the root `.yamllint.yml` and enforced by both the `.pre-commit-config.yaml` hook (`pre-commit install`) and the Gitea Actions `yamllint` workflow on PRs and pushes to `main`. Encrypted `*.enc.yml` files and generated configs are excluded; match the surrounding YAML style where the linter is permissive.

## Non-obvious rules

- New YAML files use `.yml`. Four tracked `.yaml` files are legacy — `fluxcd/cluster/flux-system/{kustomization,gotk-components,gotk-sync}.yaml` and `fluxcd/apps/razzia/kustomization.yaml` — do not rename them. `talos/clusters/*/configs/` and `terraform/**/.terraform/` are generated and gitignored, not repo content.
- Every non-encrypted YAML file starts with `---` (enforced by `yamllint`). SOPS-encrypted `*.enc.yml` files are exempt because re-encrypting them strips the marker.
- `.flux-preview/` is gitignored; use it for branch-tracking preview GitRepository/Kustomization objects.
- `.roo/` and `.roomodes` are gitignored, so files under `.roo/rules-*/` are local-only and never committed.
- Plaintext secrets are never committed. Under `**/secrets/`, only `*.enc.yml`, `*enc.env` and `kustomization.yml` are un-ignored. Encrypted files are consumed by `secretGenerator`/`secretRef`; Flux decrypts with the `sops-age` secret.
- Root `.sops.yaml` is the only SOPS config and uses path-specific `creation_rules`. A new secret path fails with `no matching creation rules` until a rule is added.
- Talos secrets are covered by the same root `.sops.yaml` (`path_regex: ^talos/clusters/home/secrets(\.enc)?\.yml$`). `sops` matches the path relative to the config file, so it works from the repo root or from `talos/clusters/home`.
- `configMapGenerator`/`secretGenerator` remap the filename the container expects (`config.yaml=config.yml`, `values.yaml=global-values.yml`) because containers expect `.yaml` while the repo mandates `.yml`.
- HelmReleases live in `flux-system`; workloads live in the app namespace. TrueCharts releases use `valuesFrom` → `global-values` (generated in `fluxcd/apps/truecharts/kustomization.yml`) and `<app>-values`.
- Flux dependency chain: `infra-controllers` → `infra-configs` → `infra-databases` → `apps`/`truecharts-apps`; `infra-configs` → `infra-iam`; `infra-monitoring` depends on `infra-controllers`. A preview Kustomization for an app should `dependsOn: infra-databases`.
- `fluxcd/kustomizeconfig.yml` must be wired via `configurations:` in any kustomization using `valuesFrom`/`secretRef`, or referenced names are not rewritten.
- Renovate tracks Kubernetes images only in `deploy.yml`, `cronjob.yml`, `login-job.yml` and charts in `helmrelease.yml`/`repository.yml`; an image tag in any other filename is invisible. Regex managers additionally track the Talos installer image in `talos/clusters/*/patches/*.yml`, the Terraform version in `terraform/talos-clusters/*/README.md` and the CNPG `imageName` in `fluxcd/infrastructure/databases/(?:recovery/)?cluster.yml`.
- The `yamllint` workflow runs on PRs and pushes to `main` touching YAML or `.yamllint.yml`, with the same pinned yamllint version as the pre-commit hook.
- PVCs that must survive pruning need `kustomize.toolkit.fluxcd.io/ssa: IfNotPresent`.
- IngressRoutes: Traefik `websecure`, host `<name>.teamg.app`, no `tls:` block (wildcard cert). The name is usually the app (`mealie`, `sonarr`) but is sometimes abbreviated (`git` for Gitea, `nas` for TrueNAS, `id` for Pocket ID).
- Use `strategy: Recreate` for any Deployment mounting a ReadWriteOnce volume (multi-attach deadlock).
- A new app must be listed in its group kustomization (`fluxcd/apps/<group>/kustomization.yml`) and, for a new group, in `fluxcd/apps/kustomization.yml` — an app that is not listed is never reconciled.
- Per-app operational docs live as `README.md` next to their manifests under `fluxcd/` (`fluxcd/**/<workload>/README.md`) and are linked from the root README guide list; keep deep operational detail there, not in the root README. The TrueNAS host inventory is the exception: it lives in the root README because the NAS-managed apps have no manifests here.
- TrueNAS is reached with `ssh ts` (`truenas.essome.internal`); the Laval host is `ssh tse` (`truenas.elessa.internal`). The host and its Docker-backed Apps are managed by TrueNAS, not Flux; only the Traefik `ExternalName` service and IngressRoutes under `fluxcd/infrastructure/configs/traefik/` are GitOps-managed. The TrueNAS API key is stored outside the repo at `~/.config/truenas/api-key` (mode `0600`, owner `gpenda`) and must never be committed. TrueNAS is not exposed as an MCP server.
- Before applying a TrueNAS system update, power off all VMs running on that host — especially on `tse`/Laval (e.g. `win11`), where a running guest keeps shutdown waiting and can leave the host hung at `reboot: machine restart`. If a TrueNAS host hangs during update reboot, power-cycle it via PiKVM (`ssh pikvm`, ATX keys `/atx/power` over `/run/kvmd/kvmd.sock`).
- The local `unifi` MCP server talks to the UniFi OS Server console directly at `https://10.25.25.4` (self-signed certificate pinned via `UNIFI_TLS_FINGERPRINT` in `opencode.json`). It is write-capable, including deletes; its API key is stored outside the repo at `~/.config/unifi/api-key` (mode `0600`, owner `gpenda`) and must never be committed. Its audit log is `~/.config/unifi/audit.jsonl`.
- The local `unifi_ucg` MCP server talks to the UniFi UCG Max gateway directly at `https://192.168.1.1` (self-signed `CN=unifi.local` certificate pinned via `UNIFI_TLS_FINGERPRINT` in `opencode.json`). It is write-capable, including deletes; its API key is stored outside the repo at `~/.config/unifi/ucg-max/api-key` (mode `0600`, owner `gpenda`) and must never be committed. Its audit log is `~/.config/unifi/ucg-max/audit.jsonl`.
- TrueCharts values: fetch upstream before overriding — `charts/library/common/values.yaml` and `charts/stable/<chart>/values.yaml` from `trueforge-org/truecharts` (raw `master` branch).

## MCP servers

- Hindsight runs in-cluster from the official Helm chart under `fluxcd/apps/ai/hindsight`, backed by the shared CNPG `hindsight` database in `fluxcd/infrastructure/databases`. Hermes Agent and all eight MCP servers run in-cluster under `fluxcd/apps/ai/` (`hermes-agent`, `mcp/{actual,garage,gitea,kubernetes,linkedin,mealie,paperless,wger}`). Deep operational detail is in [`fluxcd/apps/ai/hermes-agent/README.md`](fluxcd/apps/ai/hermes-agent/README.md) and [`fluxcd/apps/ai/hindsight/README.md`](fluxcd/apps/ai/hindsight/README.md).
- Hermes reaches MCP servers through in-cluster Services (`*.ai.svc.cluster.local`), not public hosts. `mealie-mcp`, `paperless-mcp`, `actual-mcp`, `wger-mcp` and `linkedin-mcp` are cluster-internal only; `gitea-mcp` and `kubernetes-mcp` public routes are IP-allowlisted to workstation `10.13.25.172/32` only; `garage-mcp` is public behind BasicAuth.
- `cloudflare` is the official Cloudflare API remote MCP server at `https://mcp.cloudflare.com/mcp`, using OAuth (the default; no `oauth: false` or token in the repo). Authorize with `/mcps` in OpenCode or `opencode mcp auth cloudflare`; OAuth credentials stay outside the repo. It exposes the Cloudflare API in Code Mode (`search`, `execute`) plus docs and is write-capable according to the scopes granted during OAuth consent.
- `pocket-id` is Pocket ID's built-in remote MCP server at `https://id.teamg.app/api/admin/mcp`. It authenticates with a Pocket ID API key in the `X-API-Key` request header; `opencode.json` reads the key from `~/.config/pocket-id/api-key` (mode `0600`, owner `gpenda`) via `{file:...}` so the key is never committed. The `OpenCode MCP` key has **full access** (including `admin-access:write`, so it is write-capable), is enabled by the `API keys` feature in Pocket ID, and expires **2027-03-22**; rotate it in **My account → Developers → API keys** before then and overwrite the file.
- `opencode.json` uses cluster URLs: `garage` at `https://garage-mcp.teamg.app/mcp` with BasicAuth from `GARAGE_MCP_BASIC_AUTH` in `~/.config/opencode/service.json`, and `kubernetes` at `https://k8s-mcp.teamg.app/mcp`. The global `~/.config/opencode/opencode.json` has `gitea` at `https://gitea-mcp.teamg.app/mcp`. `kubernetes` does not use OpenCode OAuth; the cluster MCP has no client auth and relies on the workstation IP allowlist.
- Hermes profile `.env` files on the `hermes-agent-data` PVC hold the per-profile model/MCP keys needed by the v1.1.1 multiplexed secret scope (`OPENCODE_GO_API_KEY` in all homes; `PAPERLESS_MCP_TOKEN` in `document-handler`, `ACTUAL_MCP_TOKEN` in `financial-planner`, `WGER_MCP_TOKEN` in `gym-trainer`, `LINKEDIN_MCP_TOKEN`/`WHISPER_API_KEY` in `job-hunt`). They must stay equal to the SOPS secrets and the MCP server secrets when rotating tokens. `HERMES_DASHBOARD_SESSION_TOKEN` is intentionally removed (OIDC only), and `HERMES_DISABLE_LAZY_INSTALLS=1` prevents v1.1.1 from adding new default plugins (`qqbot`, `weixin`) to existing profiles.
- A local rollback stack remains at `~/mcp/compose.yaml` (outside this repo, stopped) with tokens in `~/mcp/.env` (0600) and its containers/volumes retained. Do not start it while the cluster MCP servers and Hermes are running: two instances would compete for the same bot/session tokens and cron jobs. The local `~/.hermes` directory and Hindsight volume are likewise retained as rollback with the local gateway disabled.
- The TrueNAS Garage Admin API (`truenas.essome.internal:30190`) is reached by the in-cluster `garage-mcp` pod. `GARAGE_ADMIN_TOKEN` in `fluxcd/apps/ai/mcp/garage/secrets/enc.env` carries the scoped Garage scopes; `basic-auth.enc.yml` carries the Traefik BasicAuth hash and matches `GARAGE_MCP_BASIC_AUTH` in `~/.config/opencode/service.json`.

## Talos / Terraform

- Cluster `teamg`: single-node `nuc` (control plane, also schedulable as a worker), endpoint `k8s.essome.internal`.
- Manual node workflow is in `talos/clusters/home/README.md`: patch `configs/{controlplane,worker}.yaml`, then `talosctl apply-config --insecure`. `patches/cilium.yml` is control-plane-only — never apply it to a worker.
- `talos/clusters/home/patches/nuc.yml` also clears `node.kubernetes.io/exclude-from-external-load-balancers` so the control plane remains a LoadBalancer endpoint if workers are unavailable. Keep that deletion in the per-node patch — do not move it back to a shared control-plane patch.
- Terraform patch order (later wins): `common_patches` → `controlplane_patches` → `<node>.yml`.
- Terraform root module is `terraform/talos-clusters/home`; reusable modules are in `terraform/modules/`. Proxmox is no longer used: the root module still wires `modules/proxmox/vm` and is reference-only. Do not assume `terraform apply` provisions a live node; use the manual `talosctl` workflow and keep the patch files in sync.
- `talos_secrets_file` points at the decrypted, gitignored `secrets.yml` — produce it with `sops -d talos/clusters/home/secrets.enc.yml > talos/clusters/home/secrets.yml`.
- `terraform/talos-clusters/home/terraform.tfvars` selects the node: `node_name`, `machine_type`, `talos_schematic_file` and `disks`. The variable defaults (schematic `nuc11.yml`, node `beast`) are overridden there. Terraform's `version.tf` pins `1.17.2` and uses the `garage` S3 backend profile.
