# Paperless-ngx

Paperless-ngx runs the TrueCharts `paperless-ngx` chart in the `paperless-ngx`
namespace and is exposed at <https://paperless.teamg.app>. Since app 3.5.1 it
has built-in AI features. This deployment uses `qwen3.5-9b` for AI-assisted
suggestions (titles, tags, correspondents, document types, storage paths and
dates) and `bge-m3` for the LLM index, similar-document retrieval and document
chat. Both are served by one llama.cpp router container on the CachyOS host
`pc.essome.internal` (`~/llama.cpp`), outside the cluster.

| Item       | Value                                                                     |
| ---------- | ------------------------------------------------------------------------- |
| Manifests  | `fluxcd/apps/truecharts/paperless-ngx/`                                    |
| Chart      | `truecharts/paperless-ngx` 18.6.3 (app 3.5.1)                             |
| Values     | Secret `flux-system/paperless-ngx-values` (SOPS)                           |
| Chat model | `http://pc.essome.internal:1234/v1`, alias `qwen3.5-9b`                   |
| Embeddings | `http://pc.essome.internal:1234/v1`, alias `bge-m3` (`Q8_0`, 1024 dims)   |
| Edge       | IngressRoute `paperless-ngx`, Traefik `websecure`, `paperless.teamg.app`   |

A single `beellama.cpp` router container serves both models from `models.ini`
and autoloads each on its first request (neither loads at container startup).
`qwen3.5-9b` (`Qwen3.5-9B-Q8_0-SINQ`, 65,536-token context, one slot) unloads
after 15 minutes idle and reloads in ~3 s; `bge-m3`
(`--embeddings --pooling cls`, 8192-token context) stays resident once loaded.
Both model ids share the single router endpoint on port 1234; the `model` field
routes each request. See `~/llama.cpp/README.md` on the host.

## Authentication

Login is Pocket ID OIDC through Paperless's built-in django-allauth support —
there is no proxy or sidecar. The client is registered in the Pocket ID admin
as a confidential client named `Paperless-ngx`, restricted to the same allowed
user group as the other app clients.

| Item        | Value                                                                              |
| ----------- | ---------------------------------------------------------------------------------- |
| Callback    | `https://paperless.teamg.app/accounts/oidc/pocket-id/login/callback/`              |
| Issuer      | `https://id.teamg.app` (`settings.server_url` in the provider JSON)                |
| Provider id | `pocket-id` — must match the `pocket-id` segment in the callback URL                |
| Credentials | SOPS-encrypted in `PAPERLESS_SOCIALACCOUNT_PROVIDERS` in the values Secret          |
| Signups     | Both `PAPERLESS_SOCIAL_AUTO_SIGNUP` and `PAPERLESS_SOCIALACCOUNT_ALLOW_SIGNUPS` are `false` |
| Login page | Password form disabled; `PAPERLESS_REDIRECT_LOGIN_TO_SSO` sends users to Pocket ID |
| Break-glass | Django admin at `/admin/`, API tokens (used by `paperless-mcp`) |

`OAUTH_PKCE_ENABLED: true` is set in the provider JSON per the
[Pocket ID guide](https://pocket-id.org/docs/client-examples/paperless-ngx);
the guide does not ask for a PKCE toggle on the client itself. If the token
exchange fails after rollout, enable PKCE on the client's General tab.

### Account link (done 2026-11-30)

The existing `gpenda` superuser has the Pocket ID email, but allauth required
an explicit link. This was done while password login was still enabled:

1. Signed in at <https://paperless.teamg.app> with the local `gpenda` password
   (the `ADMIN_PASSWORD` in the `paperless-admin` Secret).
2. Opened **My Profile → Connect new social account → Pocket ID** and
   completed the passkey flow; the profile lists the Pocket ID social account.
3. Signed out and back in with Pocket ID to confirm.

Keep that social account linked: with signups off and the password form
disabled, an unlinked Pocket ID login is rejected. `PAPERLESS_DISABLE_REGULAR_LOGIN`
and `PAPERLESS_REDIRECT_LOGIN_TO_SSO` are now `"true"`. They do not block the
Django admin or API token authentication, so both remain available as
break-glass.

`PAPERLESS_SOCIAL_ACCOUNT_MFA_TRUSTED_AMR: phr` trusts Pocket ID's passkey MFA,
so Paperless does not ask for a second factor the IdP already performed. Email
codes (`otp`) are not trusted.

## AI configuration

The chart has no AI-specific values, so the settings are plain environment
variables on the main container. They live in the SOPS-encrypted Helm values
file under `workload.main.podSpec.containers.main.env`:

```yaml
PAPERLESS_AI_ENABLED: "true"
PAPERLESS_AI_LLM_BACKEND: openai-like
PAPERLESS_AI_LLM_ENDPOINT: http://pc.essome.internal:1234/v1
PAPERLESS_AI_LLM_MODEL: qwen3.5-9b
PAPERLESS_AI_LLM_API_KEY: sk-no-key-required
PAPERLESS_AI_LLM_REQUEST_TIMEOUT: "300"
PAPERLESS_AI_LLM_ALLOW_INTERNAL_ENDPOINTS: "true"
PAPERLESS_AI_LLM_EXTRA_PARAMS: '{"temperature": 0.6}'
PAPERLESS_AI_LLM_EMBEDDING_BACKEND: openai-like
PAPERLESS_AI_LLM_EMBEDDING_ENDPOINT: http://pc.essome.internal:1234/v1
PAPERLESS_AI_LLM_EMBEDDING_MODEL: bge-m3
PAPERLESS_AI_LLM_EMBEDDING_API_KEY: sk-no-key-required
PAPERLESS_AI_LLM_EMBEDDING_CHUNK_SIZE: "1024"
```

Why these values:

- `openai-like`, not `ollama`: `llama-server` exposes an OpenAI-compatible
  `/v1` API, while the Ollama backend expects Ollama's own API.
- The endpoints are the single router container on `pc.essome.internal`, the
  CachyOS workstation on the office LAN (10.13.25.172), reached by DNS from the
  cluster without a Traefik hop. It listens on `0.0.0.0:1234` (forwarded to
  router port 8080) and ufw is disabled on the host; do not allow Traefik to
  route it publicly.
- `qwen3.5-9b` is the `--alias` of the chat server on `pc`, and therefore the
  model id in `/v1/models`. It replaced `gemma4-12b-mtp`, whose `peg-gemma4`
  tool-call grammar produced malformed arguments (upstream llama.cpp #32561);
  Qwen3.5 uses the standard JSON tool-call path, which is reliable.
- `sk-no-key-required` is a placeholder. The router and its model instances are
  started without `--api-key` and ignore `Authorization`; Paperless would fall
  back to `fake` anyway, so this is documentation, not a secret.
- `temperature: 0.6` overrides llama-index's default of 0.1. Qwen3.5 guidance is
  explicit: greedy (near-zero) decoding causes repetitions, so the higher
  temperature is required. The host server runs with
  `--reasoning-format deepseek`: any chain-of-thought is returned in
  `reasoning_content` and `content` carries only the answer Paperless parses.
- `PAPERLESS_AI_LLM_CONTEXT_SIZE` is left at its default of 8192. Paperless
  truncates suggestion text to 4000 characters, and 8192 is the prompt budget
  for RAG; the host chat server keeps a 65536-token context for headroom.
- `bge-m3` is the embedding model, not a second chat model. It runs with
  `--embeddings --pooling cls` and an 8192-token context; Paperless' 1024-token
  chunks fit. Do not point `PAPERLESS_AI_LLM_MODEL` at it; the router selects
  the model from the request's `model` field.
- `PAPERLESS_AI_LLM_EMBEDDING_CHUNK_SIZE` 1024 is safe for bge-m3's 8192-token
  context. A smaller embedding model with a 512-token limit would need this
  lowered.
- The 300 s timeout covers waking the chat model: `--sleep-idle-seconds 900`
  unloads it after 15 minutes idle and the first request reloads in ~3 s
  (measured on the host). `bge-m3` stays resident once loaded, so embedding
  requests never wake or evict the chat model.

`PAPERLESS_AI_LLM_ALLOW_INTERNAL_ENDPOINTS` defaults to `true`, but it is set
explicitly because the endpoints resolve to a LAN address (10.13.25.172), which
Paperless's SSRF guard treats as internal. Keep it `true`.

## Enabling the features in the UI

The environment only defines the backend. After the pod rolls, an admin can
choose how suggestions are used under **Settings → Documents**:

- **ML**, **AI**, or both for the default suggestion source.
- Whether suggestions are requested automatically for documents carrying an
  inbox tag.

The **Suggest** button on a document detail page works without further
configuration. AI suggestions are additive; they never disable or replace the
existing classifier.

**Application Configuration overrides environment.** If values were ever saved
under **Settings → Application Configuration**, the database value wins over
the Kubernetes env. Clear or align those fields when changing this file.

## RAG, similar documents and document chat

`PAPERLESS_AI_LLM_EMBEDDING_BACKEND=openai-like` points Paperless at the
`bge-m3` model served by the router on `pc` (port 1234). Once the embedding
environment is live, build the index:

```sh
kubectl -n paperless-ngx exec deploy/paperless-ngx -c paperless-ngx -- \
  python manage.py document_llmindex rebuild
```

The index is refreshed daily by `PAPERLESS_LLM_INDEX_TASK_CRON` (default
`10 2 * * *`). Suggestions are then grounded in similar existing documents, and
the toolbar chat can answer over a single document or the current view.

Changing the embedding model means rebuilding the index: vectors from different
models are not comparable. Keep the alias (`bge-m3`) in sync with
`PAPERLESS_AI_LLM_EMBEDDING_MODEL`.

bge-m3 is a dense embedding model; the sparse and ColBERT heads are not used.
The host container runs with `--pooling cls` or `/v1/embeddings` returns one
vector per token and Paperless fails.

## Verifying

Check that Paperless can reach the router and both models on `pc`:

```sh
kubectl -n paperless-ngx exec deploy/paperless-ngx -c paperless-ngx -- \
  curl -s http://pc.essome.internal:1234/v1/models \
  | jq -r '.data[].id'
# qwen3.5-9b

kubectl -n paperless-ngx exec deploy/paperless-ngx -c paperless-ngx -- \
  curl -s http://pc.essome.internal:1234/health
```

`/health` and `/v1/models` do not count as activity, so polling does not keep
the chat model awake.

Check the embedding endpoint returns one 1024-dimension vector:

```sh
kubectl -n paperless-ngx exec deploy/paperless-ngx -c paperless-ngx -- \
  curl -s http://pc.essome.internal:1234/v1/embeddings \
  -H 'Content-Type: application/json' \
  -d '{"model":"bge-m3","input":["bonjour le monde"]}' \
  | jq '.data[0].embedding | length'
# 1024
```

Run one real suggestion through Paperless's AI client (the subprocess inherits
the Deployment's environment):

```sh
kubectl -n paperless-ngx exec deploy/paperless-ngx -c paperless-ngx -- sh -c '
  cd /usr/src/paperless/src &&
  python manage.py shell -c "
from paperless_ai.client import AIClient
print(AIClient().run_llm_query(
    \"Document text: Invoice from ACME for car insurance, dated 2026-01-02.\"
))
"'
```

A healthy result is a classification dictionary with a `title`, `tags`,
`correspondents`, `document_types`, `storage_paths` and `dates`, not a text
answer. A slow first call means the chat model was asleep after its 15-minute
idle timeout and is waking (~3 s); a hard timeout means the host container is
down or unreachable.

## Caveats

- **One request per model at a time.** Each `llama-server` runs with one slot
  (`-np 1`), so suggestions serialize against each other and embedding requests
  serialize against each other. The two models are separate containers, so an
  embedding request does not wait behind a chat suggestion.
- **VRAM budget.** On the RTX 4080 16 GB, `qwen3.5-9b` awake uses ~10.3 GiB,
  Whisper (`~/speaches`) ~2.0 GiB and `bge-m3` ~0.9 GiB — roughly 2–3 GiB free
  with everything resident. The chat model unloads after 15 minutes idle, so
  the typical footprint is smaller. Check `nvidia-smi` on `pc` after changes.
- **Cold starts.** The chat model sleeps after 900 s idle (`--sleep-idle-seconds
  900`) and reloads in ~3 s on the next request. `bge-m3` stays resident.
- **Privacy.** Enabling AI sends OCR text to the configured backends. Here those
  are the containers on `pc.essome.internal` on the office LAN — content leaves
  the cluster but stays in the homelab. Document text is still treated as
  untrusted input, and Paperless's system prompt tells the model not to follow
  instructions embedded in it.
- **Environment vs database.** A value saved in Application Configuration
  silently wins over the SOPS env. If AI behaves differently from this file,
  check the UI first.
