# Talos Cluster Information

One control plane node (also schedulable as a worker) and one worker node:

- `nuc` — control plane and worker (`10.25.25.190`)
  - NVMe `u-longhorn` Longhorn disk at `/var/mnt/longhorn`
  - 1 TB SATA `u-longhorn-sata` Longhorn disk at `/var/mnt/longhorn-sata`
- `hedy` — worker (`10.25.25.191`)

The previous arm64 control plane (`rpi5`) was migrated out of etcd, Kubernetes
and Longhorn and is powered off as a cold spare. Its old patch and extension
files are in git history.

**Endpoint**: `k8s.essome.internal` (Talos VIP `10.25.25.99`, active on `nuc`)
**Cluster Name**: `teamg`

```sh
export ENDPOINT="k8s.essome.internal"
export CLUSTER_NAME="teamg"
```

## Get schematic

```sh
curl -X POST --data-binary @extensions/nuc.yml https://factory.talos.dev/schematics
```

The current `nuc` extension schematic is
`f1f8d6baf3f075c2ffda68eaac86916979962407b3364a4b920a8acfceb245a5` (Talos `v1.14.2`),
which adds `i915.enable_guc=2` via `customization.extraKernelArgs` so GuC/HuC
load on Tiger Lake for Jellyfin low-power QSV encoding. The parameter is baked
into the UKI kernel command line; `KernelModuleConfig` is too late because the
`i915` extension module is already loaded by the time the config controller
runs. `hedy` still uses the prior `7cb7436598099f6f08817f9364204e32993a687c5adad12f14b00b1532dfa29c`
schematic.

## Config

Generate a base config using the existing secrets (never regenerate cluster
secrets for an existing cluster):

```sh
talosctl gen config --with-secrets secrets.yml "$CLUSTER_NAME" "https://$ENDPOINT:6443" \
  --output configs --with-docs=0 --with-examples=0 -f
```

> **Important:** the running cluster's endpoint is `https://k8s.essome.internal:6443`,
> but its service-account issuer is `https://k8s.home.arpa:6443`. Preserve the
> live `KubeServiceAccountConfig.issuer.issuerURL` when building a control-plane
> config; changing it invalidates existing service-account tokens. Taking the
> live control-plane config as the base and changing only node-specific
> documents is the safest way to rebuild a node config.

## Control Plane (`nuc`)

The control-plane patch set is [`patches/common/metrics.yml`](patches/common/metrics.yml),
[`patches/cilium.yml`](patches/cilium.yml),
[`patches/talos-backup.yml`](patches/talos-backup.yml) and
[`patches/nuc.yml`](patches/nuc.yml).

```sh
talosctl machineconfig patch configs/controlplane.yaml \
  --patch @patches/common/metrics.yml \
  --patch @patches/cilium.yml \
  --patch @patches/talos-backup.yml \
  --patch @patches/nuc.yml \
  --output configs/nuc.yml
```

`patches/nuc.yml` sets:

- hostname `nuc`
- `net0` link alias for the `enp88s0` MAC, VLAN 25 on `net0.25`, DHCP and VIP
  `10.25.25.99` on `net0.25`
- a static `/etc/hosts` entry for `k8s.essome.internal`
- the Image Factory installer, EPHEMERAL on the NVMe and both Longhorn disks:
  NVMe `u-longhorn` (`/var/mnt/longhorn`) and SATA `u-longhorn-sata`
  (`/var/mnt/longhorn-sata`)
- Longhorn default disk configuration for both paths
- deletion of the `node.kubernetes.io/exclude-from-external-load-balancers` label
- deletion of the `node-role.kubernetes.io/control-plane:NoSchedule` taint, so
  `nuc` is schedulable as a worker (two-node cluster)
- Image Factory `extraKernelArgs: [i915.enable_guc=2]`, baked into the UKI
  kernel command line so GuC/HuC load on Tiger Lake and Jellyfin can use
  low-power QSV encoding (requires booting/upgrading to the installer image)

> `nuc` is the only control-plane/etcd member. Rebooting it takes the control
> plane and etcd quorum down until it returns. Keep etcd snapshots current.

## Worker (`hedy`)

The worker patch set is [`patches/common/metrics.yml`](patches/common/metrics.yml), then
[`patches/hedy.yml`](patches/hedy.yml). It does **not** include `cilium.yml`
(control-plane-only).

```sh
talosctl machineconfig patch configs/worker.yaml \
  --patch @patches/common/metrics.yml \
  --patch @patches/hedy.yml \
  --output configs/hedy.yml
```

## Apply Configs

```sh
talosctl apply-config --insecure --nodes <node-ip> --file configs/<node>.yml
```

For a fresh install, boot the Talos Image Factory ISO/installer first and apply
the config to its maintenance-mode address. Already-installed nodes can be
updated via the normal Talos API without `--insecure`.

## Talos upgrade

Use the Image Factory installer image matching the node schematic:

```sh
talosctl upgrade --nodes <node-ip> \
  --image factory.talos.dev/metal-installer/f1f8d6baf3f075c2ffda68eaac86916979962407b3364a4b920a8acfceb245a5:v1.14.2
```

## Kubernetes upgrade

Keep every control plane node on the same Kubernetes minor version. Upgrade with:

```sh
talosctl upgrade-k8s --to <version>
```

> **Warning:** A mixed-version control plane breaks components that watch APIs only served
> by the newer version. For example, the v1.37 kube-scheduler watches `DeviceTaintRule`
> (`resource.k8s.io/v1`), which a v1.36 API server does not serve. Because the scheduler
> reaches the API through the shared endpoint (KubePrism/VIP), it can land on the older
> API server, the informer never syncs, and the scheduler stays unready (`/readyz` 500).

## Node migrations

- `hedy` was migrated from control plane to worker before the cluster moved to
  a single control-plane topology.
- The Raspberry Pi 5 node was replaced by `nuc` as the control plane in December
  2026; `nuc` is control plane + worker and `hedy` remains a worker. Longhorn
  volumes were migrated from the Raspberry Pi 5 node to `nuc` and now have two
  replicas across `nuc` and `hedy`.

## Cilium (kube-proxy replacement)

The cluster runs Cilium as its CNI with kube-proxy replacement. The default Talos
CNI (flannel) and kube-proxy are disabled by
[`patches/cilium.yml`](patches/cilium.yml).

`KubeFlannelCNIConfig` and `KubeProxyConfig` are cluster-level documents that
only exist in the **control plane** machine config, so this patch is applied to
the control plane (`nuc`) only — **never** to a worker. Workers need no CNI
change: disabling flannel/kube-proxy on the control plane removes the
`kube-flannel` and `kube-proxy` DaemonSets cluster-wide.

Cilium itself is deployed by Flux from
[`fluxcd/infrastructure/controllers/cilium`](../../../fluxcd/infrastructure/controllers/cilium).
LoadBalancer VIPs are allocated by Cilium LB IPAM
([`fluxcd/infrastructure/configs/cilium-lb.yml`](../../../fluxcd/infrastructure/configs/cilium-lb.yml))
and announced over L2 on the VLAN 25 interfaces.

Rollback: revert the control plane machine config (re-enable flannel +
kube-proxy) and remove the Cilium manifests, then restart workloads. This
requires a maintenance window, so keep the pre-change config ready.
