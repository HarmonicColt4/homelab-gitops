# Jellyfin

Jellyfin runs the TrueCharts `jellyfin` chart in the `jellyfin` namespace and is
exposed at <https://jellyfin.teamg.app>. It was migrated from the TrueNAS app
to the cluster on 2026-12-25.

| Item          | Value                                                                                   |
| ------------- | --------------------------------------------------------------------------------------- |
| Manifests     | `fluxcd/apps/truecharts/jellyfin/`                                                      |
| Chart         | `truecharts/jellyfin` 26.2.2 (app 12.4.0)                                               |
| Values        | ConfigMap `flux-system/jellyfin-values` (no secrets)                                    |
| Config PVC    | Chart-managed `jellyfin-config`, 1Gi Longhorn, mounted `/config`                        |
| Data PVC      | Chart-managed `jellyfin-data`, 10Gi Longhorn, mounted `/data`                           |
| Cache PVC     | Chart-managed `jellyfin-cache`, 5Gi Longhorn, mounted `/cache`                          |
| Logs/scratch  | Chart-default emptyDir volumes `/logs` and `/cache/transcodes`                          |
| Media         | NFS from `truenas.essome.internal`, **read-only**                                       |
| Edge          | IngressRoute `jellyfin` in namespace `jellyfin`, Traefik `websecure`, port `8096`       |
| GPU           | `gpu.intel.com/i915: 1` on `nuc`, QSV with `/dev/dri/renderD128`                        |
| Node selector | `kubernetes.io/hostname: nuc`                                                           |

## Storage layout

The chart runs with its native paths:

- `JELLYFIN_CONFIG_DIR=/config` — XML configuration, including `system.xml`,
  `encoding.xml`, `network.xml`, `database.xml` and `users/`
- `JELLYFIN_DATA_DIR=/data` — Jellyfin database, metadata, plugins, library
  root definitions, temp files, backups and generated data
- `JELLYFIN_CACHE_DIR=/cache` — image and metadata caches
- `JELLYFIN_LOG_DIR=/logs` — ephemeral logs

The chart-managed PVCs are declared through `values.yml` only; there is no
standalone PVC manifest or `existingClaim`. `persistence.data.size` is 10Gi
because the migrated runtime state is about 6GiB. Cache is persisted on a 5Gi
PVC because Jellyfin 12.4 refuses to start unless `/cache` has at least 2GiB
free.

The migrated library paths remain `/movies`, `/shows` and `/anime`. Those NFS
mounts are `readOnly: true` in the chart values. `Media` is managed by
Sonarr/Radarr; Jellyfin library options have `SaveSubtitlesWithMedia` disabled
and no metadata savers enabled, so Jellyfin does not attempt to write into the
media folders.

The old TrueNAS Jellyfin data (/mnt/fast/app-volumes/jellyfin) is left untouched
as a rollback copy. The old 5.2GiB backup archive was not migrated.

`/config/system.xml` in the migrated data has been changed from
`/config/metadata` to `/data/metadata` to match the chart-native layout.

## Intel iGPU / QSV

Jellyfin runs on the Intel iGPU on `nuc` (NUC11TNHi5, Core i5-1135G7, Iris Xe
Graphics G7 80 EU, Tiger Lake, PCI `8086:9a49`). The node requests one shared
`gpu.intel.com/i915` device from the Intel GPU device plugin; the pod runs as
`568:568` with the chart's `44, 107, 568` supplemental groups and opens
`/dev/dri/renderD128`.

Existing Jellyfin encoding config is preserved:

- `HardwareAccelerationType = qsv`
- `VaapiDevice = /dev/dri/renderD128`
- `QsvDevice` blank (single Intel GPU)
- HEVC 10-bit decode/encode, VP9 decode/encode, AV1 decode
- AV1 encoding disabled (Tiger Lake has no AV1 hardware encoder)
- Intel low-power H.264/HEVC encoders enabled

GuC/HuC are required for low-power QSV encoding on Tiger Lake. They are enabled
via the Image Factory UKI kernel argument in
[`extensions/nuc.yml`](../../../talos/clusters/home/extensions/nuc.yml)
(`i915.enable_guc=2`, schematic
`f1f8d6baf3f075c2ffda68eaac86916979962407b3364a4b920a8acfceb245a5`). Verify
after a node reboot:

```sh
talosctl -n 10.25.25.190 read /proc/cmdline | grep enable_guc
talosctl -n 10.25.25.190 read /sys/module/i915/parameters/enable_guc
talosctl -n 10.25.25.190 read /sys/kernel/debug/dri/1/gt0/uc/guc_info
talosctl -n 10.25.25.190 read /sys/kernel/debug/dri/1/gt0/uc/huc_info
```

Both GuC and HuC should report `RUNNING`.

Validate inside the pod:

```sh
kubectl -n jellyfin exec deploy/jellyfin -- ls -l /dev/dri/renderD128
kubectl -n jellyfin exec deploy/jellyfin -- \
  /usr/lib/jellyfin-ffmpeg/vainfo --display drm --device /dev/dri/renderD128
kubectl -n jellyfin exec deploy/jellyfin -- \
  /usr/lib/jellyfin-ffmpeg/ffmpeg -v verbose \
    -init_hw_device vaapi=va:/dev/dri/renderD128 \
    -init_hw_device opencl@va
```

`vainfo` must show the `iHD` driver. A forced transcode should log
`h264_qsv`/`hevc_qsv` and use low-power encoding. If the pod is rescheduled,
it stays on `nuc` because of the explicit node selector.

## Networking and reverse proxy

`network.xml` has `10.244.0.0/16` (cluster pod CIDR) and `10.25.25.0/24` in
`KnownProxies`, so Traefik's `X-Forwarded-For` client address is trusted.
`JELLYFIN_PublishedServerUrl` is set to `https://jellyfin.teamg.app`. The old
TrueNAS UDP discovery port `7359/udp` and port `30014` are not exposed by the
cluster deployment; clients use the HTTPS URL. The chart's optional
`autodiscovery` host-network broadcast proxy is left disabled.

## Migration and rollback

The migrated configuration, database, metadata, plugins, library root and
cache came from the TrueNAS host-path datasets. The old TrueNAS app is stopped
and removed from TrueNAS; its host-path dataset and snapshot/export are kept
until cleanup is confirmed. To roll back:

1. Restore the old Traefik `jellyfin` IngressRoute pointing at the `truenas`
   service on port `30013` and remove the cluster IngressRoute.
2. Start the TrueNAS Jellyfin app again.
3. Scale the cluster release to `replicas: 0`.

The old TrueNAS `/mnt/fast/app-volumes/jellyfin/data` directory was not mounted
by the TrueNAS container and was not migrated; the old backup archive was also
not migrated.
