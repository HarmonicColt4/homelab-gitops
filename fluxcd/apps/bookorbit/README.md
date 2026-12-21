# BookOrbit

BookOrbit runs as a single container in the `bookorbit` namespace and is
exposed at <https://books.teamg.app>. It is the ebook/audiobook/comic library
from `ghcr.io/bookorbit/bookorbit`, backed by the shared CloudNativePG cluster.

| Item      | Value                                                                                   |
| --------- | --------------------------------------------------------------------------------------- |
| Manifests | `fluxcd/apps/bookorbit/`                                                                |
| Image     | `ghcr.io/bookorbit/bookorbit:3.13.0`                                                    |
| Config    | ConfigMap `bookorbit-config` from `config.env`                                          |
| Secrets   | Secret `bookorbit-secrets` from SOPS-encrypted `secrets/enc.env`                        |
| Data      | PVC `bookorbit/bookorbit-data`, 5Gi on `longhorn`, mounted at `/data`                   |
| Library   | PVC `bookorbit/bookorbit-books`, 10Gi on `longhorn`, mounted at `/books`                |
| Database  | `bookorbit` on `shared-db-rw.postgres.svc.cluster.local`, role `bookorbit`              |
| Auth      | Pocket ID OIDC at <https://id.teamg.app>; local password login disabled                |
| Edge      | IngressRoute `bookorbit`, Traefik `websecure`, `books.teamg.app`                        |
| Run as    | uid/gid `568` (the TrueNAS `apps` user)                                                 |

## Library

The live library is on Longhorn and is writable, so BookOrbit can upload books,
file Library Dock entries, and write metadata back to files. The original
Calibre library remains untouched on TrueNAS at
`truenas.essome.internal:/mnt/media/books/library` as a frozen copy; BookOrbit
does not mount it directly.

The library was copied once from that NFS share into `bookorbit-books` before
the Deployment first started, preserving the Calibre layout: one folder per
author, one folder per book, with `metadata.opf` and `cover.jpg` sidecars.
BookOrbit scans it with **Folder as Book**, and `metadata.opf` is ranked above
embedded metadata in the library's **Book details come from** order.

No Calibre-Web users, reading progress, or shelves were migrated; the first
BookOrbit administrator is created fresh during setup.

## First run

1. Read the bootstrap token from Git or the generated Secret:
   ```sh
   sops -d fluxcd/apps/bookorbit/secrets/enc.env | \
     sed -n 's/^SETUP_BOOTSTRAP_TOKEN=//p'
   ```
2. Open <https://books.teamg.app> and complete setup with
   `SETUP_BOOTSTRAP_TOKEN`.
3. Create the administrator account.
4. Create a library named `Books` pointing at `/books`, with layout
   **Folder as Book**.
5. Set **Book details come from** so **metadata.opf file** is first.
6. Confirm the initial scan finds the existing books and shows their metadata
   and covers. Enable a scheduled scan as a safety net; leave automatic
   renaming and metadata write-back off until the import has been verified.

Keep `SETUP_BOOTSTRAP_TOKEN` in the config; BookOrbit requires it to be
non-empty when `NODE_ENV=production` on every boot.

## Authentication

Login uses Pocket ID OIDC, configured in BookOrbit under **Settings → OIDC /
SSO**. Provider settings are stored in the BookOrbit database, and the
Pocket ID client is stored in Pocket ID's database; neither is GitOps-managed.

| Item       | Value                                                                                 |
| ---------- | ------------------------------------------------------------------------------------- |
| Client     | Pocket ID confidential client `BookOrbit`, restricted to the `Users` group            |
| Callbacks  | `https://books.teamg.app/oauth2-callback`, `bookorbit://oauth2-callback`              |
| Issuer     | `https://id.teamg.app`                                                                |
| Scopes     | `openid profile email groups`                                                          |
| Provision  | Auto-provision enabled; local account linking enabled                                 |
| Defaults   | Standard permissions; default library access `Books`                                  |

`OIDC_ALLOW_LOCAL_ISSUERS=true` is required because `id.teamg.app` resolves to
Traefik's private address as well as Cloudflare. `DISABLE_LOCAL_AUTH=true`
turns off local password login; BookOrbit refuses to start unless an active
superuser is linked to an enabled OIDC provider. Set it back to `false` (and
reconcile) only as an emergency break-glass path.

## Database

The `bookorbit` database, role, and the `uuid-ossp`, `pg_trgm`, `unaccent`,
and `vector` extensions are declared in
`fluxcd/apps/truecharts/postgres/databases.yml`. The shared cluster's Barman
backups cover the database automatically.

The app builds `DATABASE_URL` from the `POSTGRES_*` values in `config.env` plus
the `POSTGRES_PASSWORD` in `bookorbit-secrets`.

## Backups and resizing

The `longhorn` StorageClass applies the `default` recurring-job group, so both
PVCs get a snapshot every 30 minutes (96 retained) and a block backup to
`s3://longhorn@garage/` every 4 hours (42 retained). Both PVCs carry
`kustomize.toolkit.fluxcd.io/ssa: IfNotPresent`, so pruning the app does not
delete the volumes.

That annotation makes Flux **create-only** for the PVCs: editing `storage.yml`
to a larger size changes nothing in the cluster. Expand by hand, then keep
`storage.yml` in sync:

```sh
kubectl -n bookorbit patch pvc bookorbit-books --type=merge \
  -p '{"spec":{"resources":{"requests":{"storage":"20Gi"}}}}'
kubectl -n bookorbit get pvc bookorbit-books
```

## Updates

Renovate tracks the image tag in `deploy.yml`. BookOrbit runs database
migrations automatically during startup, so the Deployment waits on the
startup probe before becoming ready. Back up the database before major
upgrades if needed; the shared CNPG backups provide point-in-time recovery.

## Verifying

```sh
kubectl -n bookorbit get pod,pvc,svc,ingressroute
kubectl -n bookorbit exec deploy/bookorbit -- wget -qO- http://127.0.0.1:3000/api/v1/health
kubectl -n bookorbit exec deploy/bookorbit -- ls -la /books
```

Log in at <https://books.teamg.app> and confirm the library lists the copied
books and that covers and metadata are populated.
