# Tinyauth

Tinyauth is the Traefik forwardAuth gate for dashboards that have no built-in
authentication. It authenticates users against Pocket ID (`id.teamg.app`) and
is exposed at <https://auth.teamg.app>; its own login page is public, but the
only way in is the Pocket ID OIDC flow.

| Item           | Value                                                                 |
| -------------- | --------------------------------------------------------------------- |
| Namespace      | `tinyauth`                                                            |
| Image          | `ghcr.io/tinyauthapp/tinyauth:v5.2.0-distroless`                      |
| Data           | PVC `tinyauth/tinyauth-data`, 1Gi on `longhorn`, mounted at `/data`   |
| OIDC client    | Pocket ID confidential client `Tinyauth`, restricted to `Users`       |
| Callback       | `https://auth.teamg.app/api/oauth/callback/pocketid`                  |
| Credentials    | SOPS-encrypted in `fluxcd/infrastructure/iam/tinyauth/secrets/enc.env` |
| Middleware     | `traefik/tinyauth` (`fluxcd/infrastructure/configs/traefik/middlewares/tinyauth.yml`) |
| Protected apps | Longhorn (`longhorn.teamg.app`), Traefik dashboard (`traefik.teamg.app`), Prometheus (`prometheus.teamg.app`), Alertmanager (`alertmanager.teamg.app`) |

## Pocket ID client

Client registration is not GitOps. Create or recreate the client in the Pocket
ID admin UI:

| Field         | Value                                                  |
| ------------- | ------------------------------------------------------ |
| Name          | `Tinyauth`                                             |
| Type          | Confidential client                                    |
| Callback URL  | `https://auth.teamg.app/api/oauth/callback/pocketid`   |
| Access        | Only members of the `Users` group                      |
| Scopes        | `openid email profile groups`                          |
| Logo          | `Tinyauth` from the Pocket ID built-in icon picker     |

Put the client ID and secret into `secrets/enc.env` and re-encrypt it from the
repo root with `sops --encrypt --in-place
fluxcd/infrastructure/iam/tinyauth/secrets/enc.env`.

## Forward-auth wiring

The shared Middleware lives in the `traefik` namespace and points at
`http://tinyauth.tinyauth.svc.cluster.local:3000/api/auth/traefik`.
`providers.kubernetesCRD.allowCrossNamespace` is enabled in the Traefik
HelmRelease, so IngressRoutes reference it with explicit `name` and `namespace`
fields:

- `longhorn-system` IngressRoute `longhorn`: `name: tinyauth`, `namespace: traefik`
- Traefik dashboard IngressRoute (Helm chart): `name: tinyauth`, `namespace: traefik`
- `kube-prometheus-stack` IngressRoutes `kps-prometheus` and `kps-alertmanager`: `name: tinyauth`, `namespace: traefik`

To gate another dashboard, add the appropriate Middleware reference to its
IngressRoute; the Tinyauth session cookie is scoped to `teamg.app`, so one
login covers every protected subdomain.
