---
title: Command Reference
description: Common deeptutor commands — flags, output schemas, examples.
quadrant: reference
---

This page documents commonly used `deeptutor` subcommands and flags. For interactive REPL usage, see [**Interactive REPL**](/docs/developers/guides/repl/). For automation patterns, see [**Agent handoff**](/docs/developers/guides/agent-handoff/).

## `folio run` — single-turn capability execution

Run one capability turn and exit. The fundamental "do-something" command for agents and scripting.

```bash
folio run <capability> "<message>" [options]
```

Built-ins: `chat`, `ask_questions`, `deep_solve`, `deep_question`, `deep_research`, `visualize`, `math_animator`, `mastery_path`, `immersive_reading`, `video_lesson` (alias `lesson`), and `audio_overview` (aliases `audio-overview`, `overview`).

### Flags

| Flag | Type | Default | What it does |
|------|------|---------|--------------|
| `--session <id>` | string | *(new)* | Resume an existing session |
| `-t / --tool <name>` | repeatable | `[]` | Select from the eight user-toggleable tools; context/capability gates still apply |
| `--kb <name>` | repeatable | `[]` | Attach a Knowledge Base |
| `--notebook-ref <id[:record,...]>` | repeatable | `[]` | Attach notebook records |
| `--history-ref <session_id>` | repeatable | `[]` | Reference a prior session |
| `-l / --language <code>` | string | `en` | Response language |
| `--config <key=value>` | repeatable | `[]` | Per-capability config override |
| `--config-json <json>` | string | — | Base config as JSON; repeated `--config key=value` flags override matching keys |
| `-f / --format <value>` | string | `rich` | Exactly `json` emits NDJSON; every other value uses rich output |

### Examples

```bash
# Simple chat turn
folio run chat "Explain quantum entanglement in plain English"

# Deep Solve with reasoning + auto-mounted RAG against a KB
folio run deep_solve "Find d/dx [sin(x²)]" --tool reason --kb math

# Generate 5 quiz questions
folio run deep_question "Linear algebra eigenvectors" \
  --config num_questions=5 --config difficulty=hard

# Deep Research, JSON stream
folio run deep_research "What's new in retrieval-augmented generation?" \
  --tool web_search --kb papers \
  --config mode=report --config depth=standard \
  --format json

# Resume a session
folio run chat "Continue from where we left off" --session sess_abc123
```

### Output — `--format rich` (default)

Rich Markdown. Deep Solve has one `responding` stage; chat hides its banner. Sample:

```text
  ✻ thinking…
  ● rag(query=chain rule, kb_name=math)
  │ Chain rule: d/dx[f(g(x))] = f'(g(x)) · g'(x)
  └ #1 rag — +5 more lines; run /show 1 to expand

  ✻ thinking…

The derivative of sin(x²) is:

**2x · cos(x²)**

[dim]session=sess_abc123 turn=turn_xyz789 capability=deep_solve rounds=2 tools=1[/]
```

### Output — `--format json`

One JSON object per line. Useful for piping into other tools:

```text
{"type": "stage_start", "stage": "responding"}
{"type": "tool_call", "content": "rag", "metadata": {"args": {"query": "chain rule", "kb_name": "math"}}}
{"type": "tool_result", "content": "Chain rule: ...", "metadata": {"tool": "rag"}}
{"type": "content", "content": "The derivative of sin(x²) is **2x · cos(x²)**", "metadata": {"call_id": "round-2", "trace_kind": "llm_chunk"}}
{"type": "progress", "content": "", "metadata": {"call_id": "round-2", "trace_kind": "call_status", "call_state": "complete", "call_role": "finish"}}
{"type": "stage_end", "stage": "responding"}
{"type": "result", "metadata": {"response": "The derivative of sin(x²) is **2x · cos(x²)**"}}
{"type": "done", "session_id": "sess_abc123", "turn_id": "turn_xyz789", "metadata": {"status": "completed"}}
```

Event types: `stage_start`, `stage_end`, `thinking`, `observation`, `content`, `tool_call`, `tool_result`, `progress`, `sources`, `result`, `error`, `session`, `session_meta`, `done`, `wait_for_input`.

## `folio chat` — interactive REPL

Drop into an interactive chat session with `/slash` commands for in-session configuration.

```bash
folio chat [options]
```

Options mirror the turn-shaping flags from `run`: `--session`, `--tool / -t`, `--capability / -c`, `--kb`, `--notebook-ref`, `--history-ref`, `--language / -l`, `--config`, and `--config-json`. Full walkthrough at [**Interactive REPL**](/docs/developers/guides/repl/).

## `folio init` — guided setup wizard

```bash
folio init                # Full setup (asks ports + LLM + embedding + search)
folio init --cli          # CLI-only (skips port questions)
folio init --home /path   # Use a non-default workspace
```

See [**Get Started**](/docs/get-started/) for the full walkthrough.

## `folio doctor` — is this workspace ready?

Answers one question before you go looking for a symptom: can Folio
start a session here? Everything is read from local settings, so the
default run touches no network.

```bash
folio doctor                  # Read local settings only
folio doctor --online         # Also send one small request to the provider
folio doctor --format json    # The same report, machine-readable (--format / -f)
folio doctor runtime          # Different report: v2 turn coordination + repository
```

Six checks run. These four checks are normally **required**: `LLM configuration`, `LLM
credentials`, `LLM endpoint`, and `Runtime storage` (the data root is
writable). `RAG prerequisites` is optional and reports failures as `WARN`.
`Provider response` is optional while skipped, but an attempted `--online`
probe is required: failure reports `FAIL` and makes the command exit 1.

| Status | Means |
|:---|:---|
| `PASS` | The check succeeded. |
| `FAIL` | A required check failed — fix this before starting. |
| `WARN` | An optional check failed; the feature it covers is unavailable. |
| `SKIP` | Nothing to check (no KBs configured, or `--online` not passed). |

**Exit code is 1 when any required check failed**, so `folio doctor`
works as a gate in a container entrypoint or CI step. `--format json`
prints `{"ok", "online", "checks": [{"key", "label", "status", "detail",
"required"}]}` — read `ok` rather than parsing the table.

## `folio start` / `folio serve`

```bash
# Launch both backend + frontend (blocking; Ctrl+C stops both)
folio start
folio start --home /path
folio start --dev                   # Frontend HMR instead of a production build
folio start --detach                # Background; stop it later with folio stop

# Backend only
folio serve --host 0.0.0.0 --port 8001
folio serve --reload                # Hot reload on file changes (dev only)
```

## `folio kb` — Knowledge Base management

### `kb list`

```bash
folio kb list                # Rich table
folio kb list --format json    # --format / -f
```

JSON output:

```json
[
  {
    "name": "physics",
    "status": "ready",
    "documents": 12,
    "rag_provider": "llamaindex",
    "is_default": true
  },
  {
    "name": "math",
    "status": "indexing",
    "documents": 4,
    "rag_provider": "llamaindex",
    "is_default": false
  }
]
```

### `kb info <name>`

```bash
folio kb info physics
```

Returns the KB's metadata, document list, statistics, and indexing state.

### `kb create <name>`

```bash
# Single document
folio kb create physics --doc chapter1.pdf       # --doc / -d

# Multiple documents
folio kb create physics --doc chapter1.pdf --doc chapter2.pdf --doc exercises.docx

# Entire directory
folio kb create textbooks --docs-dir ./my-pdfs

folio kb connect-kiwix wiki --server-url http://localhost:8080 --zim-name wikipedia_en
```

`kb create` supports text, PDF, Office, and EPUB; images require multimodal embedding and LLM support. `connect-kiwix` links a server ZIM without copying or indexing.

### `kb add <name>`

Incrementally add documents to an existing KB:

```bash
folio kb add physics -d chapter3.pdf
folio kb add physics --docs-dir ./supplements
```

### `kb delete <name>`

```bash
folio kb delete physics              # Asks for confirmation
folio kb delete physics --force      # Skip confirmation (--force / -f)
```

### `kb set-default <name>`

```bash
folio kb set-default physics
```

This marks the workspace default. The CLI REPL still starts without a KB and sends only `--kb` or `/kb` selections.

### `kb search <name> <query>`

```bash
folio kb search physics "What is angular momentum?"
folio kb search physics "..." --mode hybrid --format json  # --format / -f
```

`--mode` is engine-specific: LlamaIndex ignores it; LightRAG=`naive|local|global|hybrid|mix` (default `hybrid`); GraphRAG=`local|global|drift|basic` (default `local`).

### `kb add-github-source <name>`

Register Markdown from a repository as a tracked source:

```bash
folio kb add-github-source physics --repo owner/repo \
  --branch main --path docs/ --glob '*.md'
```

`--repo / -r` is required; `--branch / -b` defaults to `main`, `--path / -p` defaults to the repository root, and `--glob / -g` defaults to `*.md`.

### `kb remove-github-source <name>`

```bash
folio kb remove-github-source physics --source-id <id>
```

`--source-id / -s` identifies the registered source.

### `kb add-web-source <name>`

Register a bounded documentation-site crawl:

```bash
folio kb add-web-source physics --url https://docs.example.com \
  --max-depth 3 --max-pages 200
```

`--url / -u` is required; crawl depth defaults to `3` and the page budget to `200`.

### `kb remove-web-source <name>`

```bash
folio kb remove-web-source physics --source-id <id>  # --source-id / -s
```

### `kb list-sources <name>`

```bash
folio kb list-sources physics
```

Lists the registered GitHub and web sources with their latest status and synced file/page counts.

### `kb sync <name>`

```bash
folio kb sync physics
```

Immediately syncs every enabled GitHub and web source, showing its status and available change counts.

### Re-indexing

Re-indexing isn't a CLI command — it's done from the **Web UI** (Knowledge → pick KB → **Index versions** tab → **Re-index**). Useful after changing embedding models.

## `folio skill` — skill library & hubs

`folio skills` is a top-level alias for `folio skill`. Folio ships with **EduHub** — its open skill registry — built in, so there's nothing to configure: a bare slug or an `eduhub:` prefix resolves to it (`clawhub:` is also built in).

```bash
folio skill list                              # Local skills, with hub provenance
folio skill search "socratic tutor" --hub eduhub --limit 10
folio skill install eduhub:socratic-tutor     # Verify → fetch → register
folio skill install socratic-tutor@1.2.0      # Bare slug defaults to eduhub; @ pins a version
folio skill install clawhub:gh-release-notes  # Other hubs resolve via their prefix
folio skill remove socratic-tutor
```

Not a Folio user? Every [EduHub](/eduhub/) download is a standard [Agent Skills](https://agentskills.io/specification) folder, so any skill-capable agent (Claude Code, Codex, …) can unzip it into its skills directory and use it as-is.

Hub references use `<hub>:<slug>[@version]` or the owner-qualified `<hub>:<owner>/<slug>[@version]`. Every install runs the same import gate: the hub's security verdict is checked first (flagged packages are refused unless you pass `--allow-unverified`), archives are extracted with zip-slip / zip-bomb guards, support files pass a text/script suffix whitelist so binaries never land in the workspace, and the frontmatter is rewritten to the [Agent Skills](https://agentskills.io/specification) format with the always-on flag stripped, so a downloaded package can't inject itself into every system prompt. Provenance (hub, version, verdict) is recorded in `.hub-lock.json` beside the skill.

`install` flags: `--name` installs under a different local name, `--force` replaces an existing skill, `--allow-unverified` proceeds past a suspicious verdict.

EduHub is a read-only catalog: new skills and updates arrive as pull requests that add an Agent Skills folder under `eduhub/skills/<github-username>/<skill-name>/` (see [EduHub](/docs/customize/eduhub/)).

Additional registries — or overriding a built-in, e.g. pointing `eduhub` at a self-hosted mirror — are declared in `settings/skill_hubs.json`: `type: "clawhub"` points at any compatible HTTP API, `type: "command"` wraps a fetch CLI that drops the package into `{dest}`, and `"default"` chooses the hub used for bare slugs. In a multi-user deployment this host CLI operates the admin workspace: an installed skill stays invisible to other users until a grant assigns it. By contrast, an authenticated user's Web **Install** action writes to that caller's private skill library; admin-assigned skills remain grant-scoped and read-only.

## `folio session` — session inspection

### `session list`

```bash
folio session list --limit 20
```

### `session show <id>`

```bash
folio session show sess_abc123                 # Rich
folio session show sess_abc123 --format json   # Full JSON
```

JSON output (truncated):

```json
{
  "id": "sess_abc123",
  "title": "Chain rule explanation",
  "capability": "chat",
  "status": "completed",
  "messages": [
    {"role": "user", "content": "..."},
    {"role": "assistant", "content": "..."}
  ],
  "preferences": {
    "tools": ["rag", "reason"],
    "knowledge_bases": ["math"],
    "language": "en"
  },
  "created_at": "2026-05-21T14:23:01Z",
  "updated_at": "2026-05-21T14:24:38Z"
}
```

### `session open <id>` / `session delete <id>` / `session rename <id> --title <title>`

```bash
folio session open sess_abc123                    # Resume in REPL
folio session rename sess_abc123 --title "Calculus review"
folio session delete sess_abc123
```

## `folio notebook` — notebook records

```bash
# Create a notebook — it prints its 8-character id (for example a3f9c1e2)
folio notebook create research-notes --description "Daily reading log"

# Look the id up again at any time
folio notebook list

# Add a markdown record — every subcommand below takes the id, not the name
folio notebook add-md <notebook-id> paper-summary.md \
  --title "Attention is all you need" --type research

# Replace a record's content
folio notebook replace-md <notebook-id> 7c1b0d45 updated-summary.md

# Remove a record
folio notebook remove-record <notebook-id> 7c1b0d45

# Inspect
folio notebook show <notebook-id> --format json
```

Only `create` takes a notebook name, and `list` takes no argument at all. The other four subcommands need the 8-character id. Only `add-md` hides a mistake: given an unknown id it skips the write and still prints a green "Added record …". `replace-md`, `remove-record` and `show` do exit non-zero — though `replace-md` reports it as "Record not found".

`show --format` is `rich|json`; types: `chat`, `question`, `research`, `solve`, `co_writer`, `tutorbot`, `reading`, `video_learning`.

## `folio memory` — three-layer memory

Folio stores user memory in three layers (see [**Memory**](/docs/learning-workspace/memory/) for the deep dive):

- **L1** — raw event trace per surface (chat, notebook, quiz, etc.)
- **L2** — per-surface curated markdown summaries
- **L3** — cross-surface profile (recent, profile, scope, preferences)

### `memory show [target]`

```bash
folio memory show                # Default: L3 concatenated
folio memory show L3
folio memory show L2             # List all L2 surfaces
folio memory show profile        # A specific L3 doc
folio memory show chat           # A specific L2 surface doc
```

### `memory clear [target]`

```bash
folio memory clear all --force         # --force / -f; ⚠️ wipes L1+L2+L3
folio memory clear trace               # Only L1
folio memory clear chat                # Only L1 trace for the chat surface
```

### Forcing a consolidation pass

Manual consolidation isn't a CLI command — open an L2/L3 document in the Web UI (for example `/memory/l2/chat`), choose **Update memory**, then **Run**; or use the HTTP API:

```bash
curl -X POST http://localhost:8001/api/memory/runs/start \
  -H 'Content-Type: application/json' \
  -d '{"layer":"L2","key":"chat","mode":"update"}'
```

## `folio partner` — Partner lifecycle

```bash
folio partner list

folio partner create math-tutor \
  -n "Math Mentor" \
  -s "Socratic tutor specializing in algebra and calculus" \
  -m gpt-4o

folio partner stop math-tutor
folio partner start math-tutor
```

Subcommands: `list`, `create`, `start`, `stop`. `create` writes partner config and attempts to start the partner. The Web UI is the recommended place to configure channel schemas, assets, tools, and secrets; the CLI is best for listing, creating, starting, and stopping.

Partners run inside `data/partners/<partner_id>/workspace/`. See [**Partners & Channels**](/docs/channels/) for channel setup.

## `folio config show`

```bash
folio config show
```

Sample output:

```json
{
  "ports": {
    "backend": 8001,
    "frontend": 3782
  },
  "llm": {
    "binding_hint": "openai",
    "provider": "openai",
    "provider_mode": "standard",
    "model": "gpt-4o",
    "base_url": "https://api.openai.com/v1",
    "api_version": null,
    "extra_headers": {},
    "api_key": "***"
  },
  "embedding": {
    "status": "configured",
    "binding_hint": "openai",
    "provider": "openai",
    "provider_mode": "standard",
    "model": "text-embedding-3-large",
    "base_url": "https://api.openai.com/v1/embeddings",
    "api_version": null,
    "extra_headers": {},
    "dimension": 3072,
    "api_key": "***"
  },
  "search": {
    "provider": "tavily",
    "requested_provider": "tavily",
    "status": "ok",
    "fallback_reason": null,
    "base_url": "",
    "proxy": null,
    "api_key": "***"
  },
  "language": "en",
  "tools": ["rag", "web_search", "exec", "reason"]
}
```

API keys and extra-header values are masked.

## `folio module` — optional feature modules

```bash
folio module list
folio module disable solve --dry-run
folio module disable solve
folio module enable solve
# In a separate wheel environment:
folio module install solve --wheelhouse dist/modules
folio module uninstall solve --dry-run
```

`list` reports installed, enabled, and ready states separately. Stop Folio before module changes. Source checkouts support enable/disable, while install/uninstall require a wheel environment to protect tracked files. Dependencies constrain removal and disabling; inspect the dry-run plan before changing a shared deployment. Keep feature wheels at the core version and use `python -m pip check` after package changes.

## `folio plugin` — registry inspection

```bash
folio plugin list                  # Capabilities, tools, and plugin packages
folio plugin info deep_solve       # Single capability
folio plugin info rag              # Single tool
folio plugin state                 # Installed/catalog/approval state
folio plugin search                # Vendored catalog (currently empty)
folio plugin show your-plugin      # Full package metadata
# Install a reviewed wheel, inspect its permissions, then approve and enable:
folio plugin install ./plugin.whl --sha256 SHA256
folio plugin approve your-plugin
folio plugin enable your-plugin
folio plugin disable your-plugin
folio plugin rollback your-plugin  # Restore previous managed version
folio plugin uninstall your-plugin
```

`plugin info <capability>` returns:

```json
{
  "name": "deep_solve",
  "description": "Multi-step problem solving driven by the chat agent loop.",
  "cli_aliases": ["solve"],
  "stages": ["responding"],
  "tools_used": ["solve_plan", "solve_finish_step", "solve_replan", "rag", "exec", "geogebra_analysis", "reason"],
  "config_defaults": {},
  "availability": {
    "available": true,
    "install_hint": ""
  }
}
```

## `folio config providers` — auth flows

For providers that use OAuth or special token flows:

```bash
# Open Settings, select the provider and complete its sign-in flow.
folio config providers
```

## `folio book` — Knowledge Books (Guided Learning)

```bash
folio book list

# Health-check a book (KB drift + log staleness)
folio book health book_abc123

# Re-snapshot fingerprints to clear "stale page" warnings
folio book refresh-fingerprints book_abc123
```

Books are the storage layer for **Guided Learning** journeys. See [**Interactive Book**](/docs/learning-workspace/books/).

## `folio workspace` — Content Workspace

```bash
# Where is it, is it usable, how strong is the write boundary
folio workspace show

# Point Folio at an existing folder (must already exist)
folio workspace set /absolute/path/to/my-folder

# Back to the built-in default
folio workspace reset
```

The content workspace is the one folder agents may read; everything they create lands in its `outputs/`. `show` prints the path, its status, and the output security level — the strength of the boundary that keeps execution out of the rest of the folder. On Docker and server deployments the path is fixed at startup and `set` is refused. See [**Chat workspace**](/docs/learning-workspace/chat/).

## Common output schemas

### TurnRequest (what `run` sends internally)

```python
class TurnRequest(BaseModel):
    content: str
    capability: str | None = "chat"
    session_id: str | None = None
    tools: list[str] | None = None
    knowledge_bases: list[str] = Field(default_factory=list)
    language: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    notebook_references: list[NotebookReference] = Field(default_factory=list)
    history_references: list[str] = Field(default_factory=list)
    partner_group_references: list[dict[str, Any]] = Field(default_factory=list)
    attachments: list[OutgoingAttachment] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
```

### Stream event types

| Event | When | Fields |
|-------|------|--------|
| `stage_start` | A pipeline stage begins | `stage`, `metadata` |
| `stage_end` | Stage finishes | `stage` |
| `content` | User-facing markdown chunk | `content` |
| `thinking` | Reasoning | `content` |
| `observation` | Observation | `content` |
| `progress` | Status | `content` |
| `tool_call` | Invocation | `content`, `metadata.args` |
| `tool_result` | Return | `content`, `metadata.tool` |
| `sources` | Sources | `metadata.sources` |
| `result` | Result | `metadata` |
| `error` | Error | `content` |
| `session` | Identity | `metadata` |
| `session_meta` | Metadata update | `metadata` |
| `done` | Complete | top-level ids, `metadata.status` |
| `wait_for_input` | Input pause | `content` |

## See also

- [**Interactive REPL**](/docs/developers/guides/repl/) — using `folio chat` day-to-day
- [**Agent handoff**](/docs/developers/guides/agent-handoff/) — letting Claude Code / Codex drive the CLI
- [**Server API**](/docs/developers/reference/http-api/) — the HTTP / WebSocket surface from `folio serve`
