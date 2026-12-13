# Paperless-ngx

Paperless-ngx runs the TrueCharts `paperless-ngx` chart in the `paperless-ngx`
namespace and is exposed at <https://paperless.teamg.app>. Since app 3.5.1 it
has built-in AI features. This deployment uses `qwen3.5-9b` for AI-assisted
suggestions (titles, tags, correspondents, document types, storage paths and
dates) and `bge-m3` for the LLM index, similar-document retrieval and document
chat. Both are served by the in-cluster `llama.cpp` router.

| Item       | Value                                                                     |
| ---------- | ------------------------------------------------------------------------- |
| Manifests  | `fluxcd/apps/truecharts/paperless-ngx/`                                    |
| Chart      | `truecharts/paperless-ngx` 18.6.3 (app 3.5.1)                             |
| Values     | Secret `flux-system/paperless-ngx-values` (SOPS)                           |
| Chat model | Service `ai/llama-cpp`, port `8080`, preset `qwen3.5-9b`               |
| Embeddings | Same Service, preset `bge-m3` (`Q8_0`, 1024 dimensions)                   |
| Edge       | IngressRoute `paperless-ngx`, Traefik `websecure`, `paperless.teamg.app`   |

The model server is documented in
[`llama.cpp.md`](../../ai/llama.cpp/README.md): Qwen3.5-9B Q6_K at 16384-token
context (non-thinking mode), plus `bge-m3` for embeddings. `--models-max 2`
keeps both resident.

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
PAPERLESS_AI_LLM_ENDPOINT: http://llama-cpp.ai.svc.cluster.local:8080/v1
PAPERLESS_AI_LLM_MODEL: qwen3.5-9b
PAPERLESS_AI_LLM_API_KEY: sk-no-key-required
PAPERLESS_AI_LLM_REQUEST_TIMEOUT: "300"
PAPERLESS_AI_LLM_ALLOW_INTERNAL_ENDPOINTS: "true"
PAPERLESS_AI_LLM_EXTRA_PARAMS: '{"temperature": 0.6}'
PAPERLESS_AI_LLM_EMBEDDING_BACKEND: openai-like
PAPERLESS_AI_LLM_EMBEDDING_ENDPOINT: http://llama-cpp.ai.svc.cluster.local:8080/v1
PAPERLESS_AI_LLM_EMBEDDING_MODEL: bge-m3
PAPERLESS_AI_LLM_EMBEDDING_API_KEY: sk-no-key-required
PAPERLESS_AI_LLM_EMBEDDING_CHUNK_SIZE: "1024"
```

Why these values:

- `openai-like`, not `ollama`: `llama-server` exposes an OpenAI-compatible
  `/v1` API, while the Ollama backend expects Ollama's own API.
- The endpoint is the in-cluster Service, not `llama.teamg.app`: Paperless runs
  inside the cluster, so the extra DNS and TLS hop buys nothing.
- `qwen3.5-9b` is the section name in
  [`models-preset.ini`](../../ai/llama.cpp/models-preset.ini), and therefore the
  model id in `/v1/models`. It replaced `gemma4-12b-mtp`, whose `peg-gemma4`
  tool-call grammar produced malformed arguments (upstream llama.cpp #32561);
  Qwen3.5 uses the standard JSON tool-call path, which is reliable.
- `sk-no-key-required` is a placeholder. `llama-server` is started without
  `--api-key` and ignores `Authorization`; Paperless would fall back to `fake`
  anyway, so this is documentation, not a secret.
- `temperature: 0.6` overrides llama-index's default of 0.1. Qwen3.5 guidance is
  explicit: greedy (near-zero) decoding causes repetitions, so the higher
  temperature is required. Non-thinking is forced server-side with
  `reasoning = off` in the preset — it cannot be passed here, because
  openai-python rejects unknown request fields like `chat_template_kwargs`.
- `PAPERLESS_AI_LLM_CONTEXT_SIZE` is left at its default of 8192. Paperless
  truncates suggestion text to 4000 characters, and 8192 is the prompt budget
  for RAG; the model server keeps a 16384-token context for headroom.
- `bge-m3` is the embedding preset, not a second chat model. It uses
  `pooling = cls` and an 8192-token context; Paperless' 1024-token chunks fit.
  Do not point `PAPERLESS_AI_LLM_MODEL` at it.
- `PAPERLESS_AI_LLM_EMBEDDING_CHUNK_SIZE` 1024 is safe for bge-m3's 8192-token
  context. A smaller embedding model with a 512-token limit would need this
  lowered.
- The 300 s timeout covers a cold model reload. With `--models-max 2` the chat
  model and bge-m3 stay resident together, so embedding requests no longer evict
  the chat model; a request for a third model still would.

`PAPERLESS_AI_LLM_ALLOW_INTERNAL_ENDPOINTS` defaults to `true`, but it is set
explicitly because the endpoint resolves to a ClusterIP. Do not set it to
`false` while the endpoint is in-cluster.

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

`PAPERLESS_AI_LLM_EMBEDDING_BACKEND=openai-like` points Paperless at the same
`llama.cpp` Service and the `bge-m3` preset. Once the embedding environment is
live, build the index:

```sh
kubectl -n paperless-ngx exec deploy/paperless-ngx -- \
  python manage.py document_llmindex rebuild
```

The index is refreshed daily by `PAPERLESS_LLM_INDEX_TASK_CRON` (default
`10 2 * * *`). Suggestions are then grounded in similar existing documents, and
the toolbar chat can answer over a single document or the current view.

Changing the embedding model means rebuilding the index: vectors from different
models are not comparable. Keep the preset id (`bge-m3`) in sync with
`PAPERLESS_AI_LLM_EMBEDDING_MODEL`.

bge-m3 is a dense embedding model; the sparse and ColBERT heads are not used.
The preset must run with `pooling = cls` or `/v1/embeddings` returns one vector
per token and Paperless fails.

## Verifying

Both models should be `loaded` and reachable from Paperless:

```sh
kubectl -n ai exec deploy/llama.cpp -- curl -s localhost:8080/v1/models \
  | jq -r '.data[] | "\(.id) \(.status.value)"'
# qwen3.5-9b loaded
# bge-m3 loaded

kubectl -n paperless-ngx exec deploy/paperless-ngx -- \
  curl -s http://llama-cpp.ai.svc.cluster.local:8080/health
```

Check the embedding endpoint returns one 1024-dimension vector:

```sh
kubectl -n ai exec deploy/llama.cpp -- curl -s \
  http://127.0.0.1:8080/v1/embeddings \
  -H 'Content-Type: application/json' \
  -d '{"model":"bge-m3","input":["bonjour le monde"]}' \
  | jq '.data[0].embedding | length'
# 1024
```

Run one real suggestion through Paperless's AI client (the subprocess inherits
the Deployment's environment):

```sh
kubectl -n paperless-ngx exec deploy/paperless-ngx -- sh -c '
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
answer. A timeout usually means the model was swapped out and is reloading.

## Caveats

- **One request per model at a time.** Both presets run `parallel = 1`, so
  suggestions serialize against each other and embedding requests serialize
  against each other. The two models are separate processes, so an embedding
  request does not wait behind a chat-model suggestion.
- **VRAM budget.** Qwen3.5-9B Q6_K at 16384 (~8.5 GiB), Whisper and bge-m3 Q8_0
  leave roughly 4 GiB free with everything resident — about double the margin
  the old Gemma 4 12B @ 131072 (~10.4 GiB) left. Still no room for a third
  model; check `nvidia-smi` after rollout.
- **Cold starts.** `load-on-startup = 1` keeps the chat model and bge-m3
  resident, but a request for a third model can evict the least-recently-used
  one. The first request after that waits for the reload.
- **Privacy.** Enabling AI sends OCR text to the configured backend. Here that
  backend is in-cluster; no document content leaves the cluster. Document text
  is still treated as untrusted input, and Paperless's system prompt tells the
  model not to follow instructions embedded in it.
- **Environment vs database.** A value saved in Application Configuration
  silently wins over the SOPS env. If AI behaves differently from this file,
  check the UI first.
