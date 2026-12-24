# AI backends and harnesses

[中文](ai-backends-and-harness.md) · [User guide](../README.en.md)

MediaAgent handles identification, paths, policy checks and execution. Models can read information and propose actions in three places.

- **Identification backend.** When filename rules leave matches uncertain, a model reviews the collection and suggests mappings. See [Identification and verification](../concepts/recognition.en.md).
- **Chat.** Use `mediaagent chat` to look up information, prepare settings proposals or submit preview jobs and subtitle plans.
- **Harness goals.** Give a goal to DeepSeek harness (DSH), Codex or Claude Code in a separate container. It checks the available evidence and proposes work.

You can also connect MCP clients directly to MediaAgent.

## Choose a preset, list models and test

The first setup step and **Settings → AI assistant** share the chat model card. Select a backend or create one. Check the service URL, API key and model name. Presets supply the service URL. With `url_env` the URL field shows whether the value is set. Find the variable name in advanced settings. For a missing variable, add it to the deployment's `.env` and restart the service.

Only the status of a key is visible. To replace an environment variable with a saved key, open the advanced key replacement option. The common provider presets help fill in the address. For services that support listing models, fetch the list or enter a model name directly.

Testing a model sends a tool call test. A successful test saves the settings and switches the chat backend. After a failure, check the field or connection error and retry. Existing settings remain intact. Advanced options cover model limits, prices, routes by task, fallback order, credential rotation and removal.

```sh
mediaagent models presets
mediaagent models list --preset deepseek
mediaagent models test --preset deepseek --model MODEL_ID
mediaagent models add main --preset deepseek --model MODEL_ID
mediaagent models test main
```

## Usage and cost

Under **Settings → AI assistant → Cost**, check tokens and estimated cost by day, model or purpose. Home shows daily and monthly totals. For example, run `mediaagent usage --since 2026-12-01 --by purpose --json` in the CLI. Reports use UTC. Each harness tracks its own external usage.

Viewing usage or prices refreshes prices from OpenRouter automatically at most once per 24 hours. Refresh manually or turn off online price lookups if preferred. Choose a provider/model in the usage report to override prices in USD per million tokens. For example, run `mediaagent config set 'pricing.overrides."deepseek/deepseek-chat".input' 0.30`. You can price input, output, cache reads and cache writes separately. Ollama defaults to zero. Incomplete usage or pricing contributes only the known portion. Estimates do not impose a budget or stop model usage.

## Model API backends

```toml
[intelligence]
default = "deepseek"

[intelligence.backends.deepseek]
type = "model_api"
provider = "openai"
url_env = "DEEPSEEK_BASE_URL"
key_env = "DEEPSEEK_API_KEY"
model_env = "DEEPSEEK_MODEL"
```

| Key | Meaning |
|---|---|
| `type` | Currently `model_api` only |
| `provider` | `openai` for an OpenAI-compatible API (default), `ollama` for Ollama's OpenAI-compatible endpoint or `anthropic` |
| `url` / `url_env` | The respective defaults are `https://api.openai.com/v1`, `http://localhost:11434/v1` and `https://api.anthropic.com/v1` |
| `key_env` / `key_file` | API key reference. Ollama can run without a key |
| `model` / `model_env` | Model ID supplied by the service |
| `request_timeout` | Timeout per request, default 30 seconds |
| `context_chars` | Maximum context sent to a model, default 16000 characters. Oversized collections trigger `decision_budget` |
| `max_tokens` | Maximum tokens per response, default 1500 |
| `max_turns`, `max_tool_calls`, `deadline` | Limits per decision, default six turns, 12 tool calls and 120 seconds total. Chat defaults to ten turns and 24 tool calls |

### Routing, fallback and independent review

```toml
[intelligence]
default = "deepseek"
reviewer = "claude"                       # Optional independent review

[intelligence.routing]
chat = "deepseek"
recognition = "deepseek"                  # Single file
complex_collection = "deepseek"           # Collection with multiple videos

[intelligence.fallback]
deepseek = ["local"]                      # Try in order if the primary is unavailable
```

- Each purpose uses `intelligence.routing.PURPOSE` first, then `intelligence.default`. If both are absent, MediaAgent uses the only available backend or asks you to choose when there are several. Run `mediaagent config show` to see the chat backend and how it was selected.
- Identification tries the `fallback` list in order only for `remote_unavailable`, `backend_unavailable` or `remote_quota`. Chat reports quota and other errors directly.
- The `reviewer` must differ from both the main planning backend and its fallbacks. When configured, it must agree with proposed mappings. A disagreement stops the entire collection for manual review and shows the reviewer's question.
- If identification still receives HTTP 402 after trying the available backends, it records `remote_quota` for insufficient balance or quota. It retries no sooner than 30 minutes later, without using the retry budget.

## Chat

Keep passwords, tokens and API keys out of chat. MediaAgent saves messages in the state database and sends them to the chat model. Use the private fields in settings for secrets. In the CLI, use `credentials set` to rotate credentials interactively. Existing `*_env` references keep working.

```sh
mediaagent chat 'List downloads in nas1 that are still unorganized'
mediaagent chat 'Continue' --session SESSION
mediaagent chat 'Organize the attached files' --files /config/state/refs.json --execution apply
```

- Use the returned `session` to continue a conversation. The `--turn` option lets you retry a turn with the same input without repeating the work. Session and turn IDs each have 32 hexadecimal characters.
- Chat submits preview jobs by default. Explicit `--execution apply` requests a job that waits for your approval.
- Chat can generate settings proposals and subtitle plans. It cannot approve or apply them and will not request passwords or tokens.
- When `[goals]` is configured, chat can send a multi-step goal to a harness using the `--execution` mode selected for the turn.

Chat requires a `model_api` backend. Each turn requests a reply in the interface language active at the start of the turn. A language change applies to the next turn. Previous messages and filenames stay unchanged. [Interface language](../reference/configuration.en.md#ui)

## MCP

### Local stdio

```sh
docker compose exec -T mediaagent mediaagent mcp
```

Use this as the MCP client's startup command. Anyone who can run the command can already administer the container. The stdio transport relies on that access control.

### HTTP

1. Put the certificate and private key in `tls/cert.pem` and `tls/key.pem` on the host. Let the container UID read them.
2. Set `MEDIAAGENT_MCP_TOKEN` in `.env` to at least 32 ASCII characters without whitespace.
3. Enable the MCP listener in `config.toml`.

```toml
[mcp]
bind = "0.0.0.0"
port = 8765
token_env = "MEDIAAGENT_MCP_TOKEN"
allowed_hosts = ["localhost:8765", "127.0.0.1:8765"]
tls_certificate = "/run/secrets/mcp_cert"
tls_key = "/run/secrets/mcp_key"
```

4. Start it with `docker compose --profile mcp up -d`. Connect the client to `/mcp` over TLS and send `Authorization: Bearer <token>`.

Listeners outside loopback require TLS to start. The service checks the `Host` header against `allowed_hosts` to prevent DNS rebinding. Compose publishes only on `127.0.0.1:8765` on the host by default. Use an SSH tunnel from another machine or adjust the port binding for your network.

### Tools available to MCP clients

Standard MCP (`stdio` and `http`) exposes `mcp` tools for querying status and information, generating plans and settings proposals, submitting goals and organization jobs and canceling jobs. Administrators approve jobs, goals and settings proposals in **Organize** or approve and execute from the local CLI.

The `goal-http` transport exposes `planner` and `goal` tools to authenticated harness sessions. A local `mediaagent call` can select any registered capability by name, but `submit_organization` and `queue_harness_goal` require a running chat turn. The `goal_context` and `goal_propose_*` tools require an active goal session. See [Capabilities and MCP tools](../reference/capabilities.en.md).

## Limit the files in a regular goal

With `mediaagent goal` and no `--harness`, omitting `--files` or passing the empty list `[]` causes planning to scan **all configured source folders**. For one file, save a nonempty list such as `[{"root":"nas1","path":"Film.2024.mkv"}]` in `state/refs.json` and pass that file to the command.

```sh
mediaagent goal organize_and_scrape --files /config/state/refs.json --approval manual --execution dry_run
```

## Harness goals

A harness runs in its own container and accesses MediaAgent through an MCP session scoped to the current goal. It can check evidence and propose work. Execution stays with MediaAgent.

### Configuration

1. In `config.toml`, enable `[goals]`, your chosen `[goals.backends.*]` and `[goal_mcp]`.

```toml
[goals]
default = "dsh"
mcp_url = "https://goal-mcp:8765/mcp"

[goals.backends.dsh]
url = "http://harness-dsh:8786"
key_env = "MEDIAAGENT_DSH_RUNNER_KEY"
timeout = 420

[goal_mcp]
bind = "0.0.0.0"
port = 8765
allowed_hosts = ["goal-mcp:8765"]
tls_certificate = "/run/secrets/mcp_cert"
tls_key = "/run/secrets/mcp_key"
```

2. Put a server certificate covering `goal-mcp` in `tls/cert.pem`, its key in `tls/key.pem` and the issuing CA in `tls/ca.pem`. Harness containers use this CA to verify the connection.
3. In `.env`, supply your chosen model's API key and a separate runner key (`MEDIAAGENT_DSH_RUNNER_KEY`, `MEDIAAGENT_CODEX_RUNNER_KEY` or `MEDIAAGENT_CLAUDE_RUNNER_KEY`). Use 32 to 200 ASCII letters, digits or `._~-` characters for each runner key. DSH uses DeepSeek's Anthropic Messages API. Set `DSH_MESSAGES_BASE_URL` for a custom address or leave it empty to use the official endpoint. DSH reads `DEEPSEEK_MODEL`. Use `CODEX_HARNESS_MODEL` and `CLAUDE_HARNESS_MODEL` to specify Codex and Claude Code models and `*_HARNESS_VERSION` for the harness version.

For a custom goal MCP URL, set both `mcp_url` under `[goals]` and `MEDIAAGENT_GOAL_MCP_URL` in `.env`. The runner requires an exact match between the request and the environment variable. The `mcp_url` must omit usernames and passwords and use HTTPS outside loopback. The `timeout` ranges from 1 to 1800 seconds and defaults to 420.

### Run a goal

```sh
docker compose --profile goals --profile dsh up -d
docker compose exec mediaagent mediaagent goal 'Organize the attached downloads and list files that need review' --harness dsh --files /config/state/refs.json --execution dry_run
docker compose exec mediaagent mediaagent goals status GOAL_ID
```

When building from source, add `--build` after `up`. Using `--harness` without a name selects `default` under `[goals]`. Supply a list of source references in `refs.json`, for example `[{"root":"nas1","path":"Season 1/E01.mkv"}]`. The `goal-worker` dispatches at most one queued goal per cycle and waits 10 seconds by default after each dispatch. To dispatch manually, use `mediaagent goals dispatch [GOAL_ID]`.

Check `goals status` for two lists.

- `children` contains jobs and proposals submitted by the harness.
- `pending` contains files, jobs and proposals that need your attention.

For an `apply` goal, approve organization jobs with `mediaagent jobs resume JOB_ID --approve --plan PLAN_ID`. Approve link conversion, subtitle and download proposals one at a time with `mediaagent goals approve GOAL_ID PROPOSAL_ID`.

Approving a preview goal keeps it in preview mode.

### Sessions and permissions

- Each dispatch generates a random session token for the harness to connect to `goal-mcp`. The database stores only its digest. The session expires when the goal ends or times out (`timeout` plus 30 seconds).
- The `goal-mcp` service offers read-only tools for sources, subtitles, TMDB and libraries, plus goal-specific tools prefixed with `goal_`. A harness can read its current goal, query information and propose organization, subtitles, link conversions and downloads. When a goal includes files, its organization proposals must stay within that list.
- Harness containers use only the internal `goal-runners` and outbound `harness-egress` networks. They have no access to the media storage or credential directories.
