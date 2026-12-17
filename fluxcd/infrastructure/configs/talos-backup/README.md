# Talos etcd backup

Talos API etcd snapshots, compressed with zstd, encrypted client-side with age, and uploaded to Garage on TrueNAS. Both jobs live in namespace `talos-backup` and run the upstream [talos-backup](https://github.com/siderolabs/talos-backup) image.

| Item       | Value                                                              |
| ---------- | ------------------------------------------------------------------ |
| Manifests  | `fluxcd/infrastructure/configs/talos-backup/`                      |
| Talos patch | `talos/clusters/home/patches/talos-backup.yml` (control-plane only) |
| Namespace  | `talos-backup`                                                     |
| Image      | `ghcr.io/siderolabs/talos-backup:v0.1.0`                           |
| Garage     | bucket `talos-etcd`, key `talos-etcd-backup`, `http://truenas.essome.internal:30188` |
| Encryption | age X25519; recipient public key in `cronjob.yml`                  |

## Schedules and retention

| CronJob                 | Schedule       | Prefix    | Garage lifecycle expiry | Kept |
| ----------------------- | -------------- | --------- | ----------------------- | ---- |
| `talos-backup-hourly`   | `17 * * * *`   | `hourly/` | 7 days                  | 168  |
| `talos-backup-daily`    | `23 3 * * *`   | `daily/`  | 30 days                 | 30   |

Each run takes a consistent snapshot through the Talos API, compresses it with zstd, encrypts it with `age`, and uploads `<prefix>/teamg-<timestamp>.snap.zst.age`. Garage runs its lifecycle worker once daily at midnight UTC, so expired objects can disappear up to a day after their expiry date.

## Talos access and encryption

The CronJob uses a short-lived credential projected by a `talos.dev/v1alpha1 ServiceAccount` with only `os:etcd:backup`. This requires the control-plane-only `KubeTalosAPIAccessConfig` in `talos/clusters/home/patches/talos-backup.yml`, which allows the role only from namespace `talos-backup`. Talos creates the `talos` Service in the `default` namespace and the `serviceaccounts.talos.dev` CRD.

The age private key is stored in Infisical under `Homelab` / `production` / `/talos`:

- `ETCD_BACKUP_AGE_PRIVATE_KEY`
- `ETCD_BACKUP_AGE_PUBLIC_KEY`

The public key is in `cronjob.yml`. The private key must never be committed to Git or stored in Kubernetes. Use **classic X25519** keys (`age-keygen -pq=false`): talos-backup v0.1.0 uses age v1.3.2 and cannot parse age 1.4's post-quantum `age1pq...` recipients. If you rotate the key, keep the previous private key until all snapshots encrypted to it have expired.

The Garage S3 credentials are in the SOPS-encrypted `secrets/garage.enc.yml` Secret (`talos-backup-garage`). The key is bucket-scoped read/write only; lifecycle rules are configured on the bucket `talos-etcd`.

## Testing

```sh
kubectl -n talos-backup create job --from=cronjob/talos-backup-hourly talos-backup-test
kubectl -n talos-backup logs -f job/talos-backup-test
```

Verify a new object exists under `hourly/` in `talos-etcd`, then remove the test job. A job is successful only if the full upload succeeded; failed jobs are retried up to the configured backoff and kept for inspection.

## Recovering from a snapshot

Recovery needs all of the following:

- this repository and the SOPS age key able to decrypt `talos/clusters/home/secrets.enc.yml`;
- the backup age private key from Infisical (`ETCD_BACKUP_AGE_PRIVATE_KEY`);
- access to the `talos-etcd` Garage bucket (credentials in `secrets/garage.enc.yml`).

An etcd snapshot contains all Kubernetes state, including cluster Secrets. Treat it as sensitive, keep temporary copies private (`umask 077`), and shred them after use. It does **not** contain Talos machine configuration or the cluster secrets bundle; those come from `talos/clusters/home/secrets.enc.yml` and the patch files in Git.

1. Download the desired snapshot from Garage, e.g. with an S3 CLI/UI:
   ```sh
   # example credentials/endpoint from secrets/garage.enc.yml and the Garage config
   aws --endpoint-url http://truenas.essome.internal:30188 --region garage \
     s3 cp s3://talos-etcd/hourly/<object> ./latest.snap.zst.age
   ```
2. Decrypt and decompress to a private file:
   ```sh
   umask 077
   # save ETCD_BACKUP_AGE_PRIVATE_KEY from Infisical to ./etcd-backup.age (mode 0600)
   age -d -i ./etcd-backup.age ./latest.snap.zst.age | zstd -d > ./db.snapshot
   shred -u ./etcd-backup.age ./latest.snap.zst.age
   ```
3. Restore `rpi5` following the Talos disaster recovery guide. If the node is alive and etcd is corrupted, wipe the ephemeral partition and reboot:
   ```sh
   talosctl -n 10.25.25.186 reset --graceful=false --reboot --system-labels-to-wipe=EPHEMERAL
   ```
   Once etcd is in `Preparing`, bootstrap it from the snapshot:
   ```sh
   talosctl -n 10.25.25.186 bootstrap --recover-from=./db.snapshot
   ```
   For a full node rebuild, reinstall Talos from the same schematic/secrets/patches, then run the same bootstrap recovery. Finally verify etcd health, `kubectl get nodes`, and Flux reconciliation, then shred `./db.snapshot`.

Persistent volume data is not part of etcd snapshots; it is covered by the existing Longhorn and CloudNativePG backups in Garage. Garage and the Git origin (Gitea) both share TrueNAS, so copies also protect against `rpi5`/cluster loss but not TrueNAS or pool loss; keep an offsite copy of the latest snapshot and recovery keys if needed.

## Defragmentation

After the initial etcd defrag on 2026-12-18, the database was ~85 MB (down from 470 MB) and a compressed/encrypted snapshot is ~33 MB. If fragmentation grows again (`talosctl -n 10.25.25.186 etcd status` shows `DB SIZE` much larger than `IN USE`), schedule a maintenance window: suspend Flux (`flux suspend kustomization/helmrelease --all -n flux-system` and `flux suspend source git --all -n flux-system`), suspend the Longhorn/Renovate CronJobs and CNPG `ScheduledBackup`s, take a manual pre-defrag snapshot, run `talosctl -n 10.25.25.186 etcd defrag`, verify health, then resume everything in reverse order.
