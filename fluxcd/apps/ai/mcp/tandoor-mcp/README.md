# Tandoor Recipes MCP

[`cliftonz/tandoor-recipes-mcp`](https://github.com/cliftonz/tandoor-recipes-mcp)
exposes the [Tandoor Recipes](https://tandoor.dev/) API as MCP tools — recipes,
meal plans, shopping lists, pantry inventory, foods and units, plus optional
cook log, recipe books, import/export, household and admin sections. It serves
Streamable HTTP in-cluster only; there is no Traefik route.

| Item       | Value                                                                     |
| ---------- | ------------------------------------------------------------------------- |
| Manifests  | `fluxcd/apps/ai/mcp/tandoor-mcp/`                                         |
| Workload   | `Deployment/tandoor-mcp`, 1 replica, `strategy: Recreate`                 |
| Image      | `ghcr.io/cliftonz/tandoor-recipes-mcp:3.5.2` (Renovate-tracked)           |
| Service    | `ai/tandoor-mcp`, ClusterIP port `3737`                                   |
| Edge       | None — deliberately no IngressRoute                                       |
| Backend    | `http://tandoor-recipes.tandoor-recipes.svc.cluster.local:10029`          |
| Secrets    | `TANDOOR_TOKEN` and `TANDOOR_MCP_HTTP_TOKEN` in SOPS `secrets/enc.env`    |
| Tool scope | Every section enabled except `ai`                                         |
| Consumer   | `hermes-agent` (`tandoor` in its `mcp_servers`)                           |

## Why it looks like this

- **No IngressRoute.** The server holds a Tandoor API token that acts as the
  owning user, so a public hostname would be a public account takeover. Only
  in-cluster clients reach it, on the ClusterIP Service.
- **One replica with `strategy: Recreate`.** The HTTP transport keeps a process
  session store, so two pods behind the Service would hand a client a session it
  cannot resume. The workload is stateless, so a recreate costs a few seconds.
- **TCP probes, not `httpGet`.** `/mcp` only answers a `POST` carrying MCP
  headers and rejects plain `GET`s, which an `httpGet` probe would read as a
  failure. A TCP probe is enough to know the server is bound.
- **Read-only root filesystem.** `HOME=/tmp`, `/tmp` is a 64Mi `emptyDir`, and
  `/data` (the image's `TANDOOR_MCP_DATA_DIR`) is a second `emptyDir`. Files
  written by `upload_user_file` or `download_file` therefore disappear when the
  pod restarts — that is intentional, nothing durable belongs to this pod.
- **The tool surface is locked at boot.** Over HTTP the server disables its
  runtime `enable_tool_group`/`disable_tool_group` tools, so the section env
  vars in `deploy.yml` are the only lever. They are also the only way to reach
  the `full` tier, which adds the delete, merge, batch-update, `preview_*` and
  unit-conversion tools that `simple` hides.
- **`ai` stays off.** `TANDOOR_MCP_AI` is deliberately unset: no AI provider is
  configured in Tandoor, so `import_recipe_from_image`, `*_ai_properties`,
  `ai_step_sort` and `ai_provider` CRUD would only fail at call time.

## Tool sections

Tiered sections take `off`, `simple` or `full`; toggles take `off` or `on`.

| Section           | Mode (here) | What the extra tier adds                                              |
| ----------------- | ----------- | --------------------------------------------------------------------- |
| `recipes`         | `full`      | Recipe/keyword delete and merge, steps, ingredients, custom filters, files, share links |
| `meal-plan`       | `full`      | `auto_meal_plan`, bulk plans, meal type CRUD, iCal export             |
| `shopping`        | `full`      | List and supermarket CRUD, list recipes, category merge                |
| `inventory`       | `full`      | Location and entry CRUD, inventory log                                 |
| `foods`           | `full`      | Food/unit delete and merge, unit conversions, properties, FDC lookup   |
| `cooklog`         | `on`        | `cook_log` CRUD                                                        |
| `recipe-books`    | `on`        | Recipe book CRUD and entries                                           |
| `import-export`   | `on`        | `export_recipes`, import queues, bookmarklet and open-data imports     |
| `household-space` | `on`        | Spaces, households, users, groups, invite links, user preferences      |
| `admin`           | `on`        | Server settings, automations, user files, view logs, access tokens, storages, connectors, syncs |
| `ai`              | `off`       | AI providers and image import (no provider configured)                 |

`TANDOOR_MCP_INCLUDE_ONLY` / `TANDOOR_MCP_EXCLUDE` are not set; if you add one,
it is applied on top of the sections above.

## First-time setup

Both values in `secrets/enc.env` are SOPS placeholders (`REPLACE_ME`) until
filled in. While they are placeholders, every request returns `401`.

### 1. Create the Tandoor API token

In the Tandoor UI (*Settings → API Tokens*) create a token for the account the
MCP server should act as. That account's permissions are the hard ceiling —
several `admin` tools (`get_server_settings`, `access_token` CRUD, `storage`,
`connector`, `sync`) only work for a superuser and return `403` otherwise, while
the recipe and shopping tools work for a normal user.

### 2. Generate the shared bearer

`TANDOOR_MCP_HTTP_TOKEN` gates `/mcp` and must be at least 32 characters:

```sh
openssl rand -hex 32
```

### 3. Fill in the encrypted secret

```sh
sops fluxcd/apps/ai/mcp/tandoor-mcp/secrets/enc.env
```

Commit the result. The `secretGenerator` hash changes, so the Deployment rolls
on its own and the new env reaches the pod.

Verify the transport and the token together:

```sh
kubectl -n ai port-forward svc/tandoor-mcp 13737:3737 &
# secretGenerator appends a hash to the name, so look it up first.
SECRET=$(kubectl -n ai get secret -o name | grep tandoor-mcp-config)
TOKEN=$(kubectl -n ai get "$SECRET" -o jsonpath='{.data.TANDOOR_MCP_HTTP_TOKEN}' | base64 -d)
curl -sS -X POST http://127.0.0.1:13737/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"1"}}}'
```

Expect a `200` with an SSE `initialize` result whose `serverInfo.name` is
`@cliftonz/tandoor-recipes-mcp`; a `401` means the bearer is wrong or still
`REPLACE_ME`.

## Verifying the surface

Continue the session from above with `notifications/initialized`, then
`tools/list`, and check the families are present: `cook_log`, `recipe_book`,
`export_recipes`, `list_users`, `access_token` and `storage`. `ai_*` and
`import_recipe_from_image` must be **absent** — that is the `ai` section being
off, not a broken deployment.

## Connecting a client

In-cluster clients use the Service directly, skipping the TLS hop:

```yaml
mcp_servers:
  tandoor:
    url: http://tandoor-mcp.ai.svc.cluster.local:3737/mcp
    enabled: true
    headers:
      Authorization: Bearer ${TANDOOR_MCP_TOKEN}
```

That is exactly how [`hermes-agent`](../../hermes-agent/config.yml) is wired,
with `TANDOOR_MCP_TOKEN` supplied from its own SOPS secret. Remote clients need
a tunnel to the Service; `opencode.json` intentionally has no entry for this
server.

## Upgrades

Renovate tracks the image tag in `deploy.yml` (the `kubernetes` manager). Merging
its PR is the whole upgrade. The pod holds no persistent state, so no migration
or backup step is involved; the tokens live in a separate Secret and survive.

## Rollback

```sh
# Pin the previous tag in Git and let Flux reconcile.
flux reconcile kustomization apps --with-source

# Or, as a stopgap that Flux reverts on the next reconcile:
kubectl -n ai set image deploy/tandoor-mcp \
  tandoor-mcp=ghcr.io/cliftonz/tandoor-recipes-mcp:<previous-tag>
```

## Troubleshooting

| Symptom                                  | Check                                                                                          |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------- |
| `401` from `/mcp`                        | `TANDOOR_MCP_HTTP_TOKEN` is wrong or still `REPLACE_ME`; check the Secret and the client header. |
| `200` on initialize but tool calls fail   | `TANDOOR_TOKEN` is invalid/revoked — recreate it in the Tandoor UI and update `secrets/enc.env`. |
| Tools are missing after an upgrade        | The upstream section env var names changed; compare `TANDOOR_MCP_*` against `build/lib/sections.js` in the image. |
| `403` on admin or household tools         | The token's user is not a superuser — expected for a normal account.                            |
| `ai_*` tools absent                       | `TANDOOR_MCP_AI` is unset on purpose; see above.                                                |
| "Session not found" errors                | More than one pod is serving `/mcp`; check `replicas` and that the rollout finished.             |
| Files from `download_file` vanish          | `/data` is an `emptyDir`; nothing on this pod is durable by design.                             |

## Rotation

Rotate `TANDOOR_TOKEN` in the Tandoor UI, then save the new value with `sops`
— the `secretGenerator` hash change rolls the Deployment on its own. Rotating
`TANDOOR_MCP_HTTP_TOKEN` additionally requires updating every client header
(currently only `hermes-agent`, via its SOPS secret).
