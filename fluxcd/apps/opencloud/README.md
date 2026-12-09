# OpenCloud

OpenCloud runs as a single all-in-one container in the `opencloud` namespace and
is exposed at <https://cloud.teamg.app>.

| Item   | Value                                                                 |
| ------ | --------------------------------------------------------------------- |
| Image  | `opencloudeu/opencloud-rolling`                                       |
| Data   | PVC `opencloud/opencloud-data`, 100Gi on `longhorn`, at `/var/lib/opencloud` |
| Config | Secret `opencloud/opencloud-config-*` at `/etc/opencloud`; env in `config.env` |
| Auth   | Pocket ID OIDC at <https://id.teamg.app>                              |
| Edge   | IngressRoute `opencloud`, Traefik `websecure`                         |
| Run as | uid/gid `568`                                                         |

## Deployment

One binary contains every service (proxy, idm, nats, search, storage-users,
thumbnails, web), so one replica is the whole deployment. `strategy: Recreate`
is required by the `ReadWriteOnce` volume, and the Deployment is hand-written
because the community charts are archived. `PROXY_TLS=false`: Traefik terminates
TLS and the proxy speaks HTTP on `:9200`.

## Data volume

`STORAGE_USERS_DRIVER=posix` keeps file metadata in extended attributes
(`user.oc.*`) and relative symlinks, so any copy must preserve both:

```sh
rsync -aHX --numeric-ids /var/lib/opencloud/ <destination>/
```

NFS and SMB drop or rewrite `user.*` xattrs and corrupt the tree, so the volume
stays on Longhorn.

## Configuration

- `config.env` is rendered into the `opencloud-env-*` ConfigMap and consumed
  with `envFrom`; the name hash rolls the pod on change.
- `/etc/opencloud` is a Secret (`secrets/opencloud.enc.yml`,
  `secrets/csp.enc.yml`) copied into an `emptyDir` by an initContainer. Edit it
  with `sops fluxcd/apps/opencloud/secrets/opencloud.enc.yml`.
- `csp.yaml` allows the extension origins plus `https://id.teamg.app` and
  `wss://id.teamg.app`.

## Authentication (Pocket ID)

The built-in `idp` service is excluded, so there is no local password login; the
`idm` store stays for file ownership. Pocket ID groups carry an `opencloud_role`
claim that maps to the OpenCloud role:

| Group                   | Claim                 |
| ----------------------- | --------------------- |
| `opencloud_admins`      | `opencloudAdmin`      |
| `opencloud_spaceadmins` | `opencloudSpaceAdmin` |
| `opencloud_users`       | `opencloudUser`       |
| `opencloud_guests`      | `opencloudGuest`      |

Users must be in one of these groups or the login fails with "not yet
authorized". Accounts are matched by `preferred_username` against the local
username, so the Pocket ID usernames (`gpenda`, `gmorin`) must stay equal to the
OpenCloud usernames; unknown usernames are auto-provisioned.

Clients are public PKCE clients, so no secret is stored:

| Client            | Client ID                              | Callbacks                                                            |
| ----------------- | -------------------------------------- | -------------------------------------------------------------------- |
| OpenCloud         | `ce92a35b-b5bc-4a45-9e6f-ff7d6c973b45` | `/`, `/oidc-callback.html`, `/oidc-silent-redirect.html`; logout `/` |
| OpenCloud Desktop | `OpenCloudDesktop`                     | `http://127.0.0.1`, `http://localhost`                               |
| OpenCloud Android | `OpenCloudAndroid`                     | `oc://android.opencloud.eu`                                          |
| OpenCloud iOS     | `OpenCloudIOS`                         | `oc://ios.opencloud.eu`                                              |

The desktop and mobile IDs are hardcoded in those apps and advertised through
WebFinger. Client registration is not GitOps; recreate the clients in Pocket ID
after a rebuild, with PKCE and a custom client ID for desktop/mobile.

After an identity-provider change, an existing desktop account still holds the
old ID token and rejects the new subject with "Incorrect user". Log out and back
in, or remove and re-add the account.

## Web extensions and search

Each extension is an initContainer that copies its release image into an
`emptyDir` served at `WEB_ASSET_APPS_PATH`; bumping the image tag updates it.
`cast` ships under `/usr/share/nginx/html/cast`, not `apps/`.

`SEARCH_EXTRACTOR_TYPE=tika` extracts text from PDF/DOCX uploads for full-text
search; Tika is stateless and resource-capped separately.

## Admin account

The OpenCloud admin account is the local user `gpenda`; with Pocket ID it logs
in through the `opencloud_admins` group. Its IDM password is no longer usable,
and `IDM_ADMIN_PASSWORD` only matters on first IDM initialisation.

## Backups

The `longhorn` StorageClass applies the `default` recurring-job group (snapshot
every 30 minutes, 96 retained; block backup to `s3://longhorn@garage/` every 4
hours, 42 retained). The PVC carries the
`kustomize.toolkit.fluxcd.io/ssa: IfNotPresent` annotation, so pruning the app
keeps the volume and makes the PVC create-only: expand it by hand and keep
`storage.yml` in sync.

```sh
kubectl -n opencloud patch pvc opencloud-data --type=merge \
  -p '{"spec":{"resources":{"requests":{"storage":"100Gi"}}}}'
```

## Verifying

```sh
kubectl -n opencloud get pod,svc,ingressroute
kubectl -n opencloud exec deploy/opencloud -- curl -sf http://127.0.0.1:9200/healthz
kubectl -n opencloud exec deploy/opencloud -- ls /opt/web-extensions
```

Log in at <https://cloud.teamg.app>, then check that a PDF is found by a word
inside it (Tika) and that the extension apps appear in the app menu.
