---
title: Folio CLI
description: Drive every Folio capability from the terminal — interactive REPL, single-turn execution, agent handoff.
quadrant: how-to
---

Folio is built around an **agent-native CLI**: core runtime surfaces have terminal mirrors, turn execution can stream JSON for machine consumers, and the supported automation surface is documented in a single skill file that AI agents can read and drive autonomously. Some browser-first workflows (for example Learning notebook editing and Memory Workbench review) still live in the Web UI or HTTP API.

This section covers:

- [**Commands**](/docs/developers/reference/cli/) — every top-level command and subcommand group with flags, schemas, and examples
- [**Interactive REPL**](/docs/developers/guides/repl/) — drive a long chat session with `/slash` commands inline
- [**Agent handoff**](/docs/developers/guides/agent-handoff/) — let Claude Code, Codex, OpenCode, or Hermes drive `deeptutor` for you
- [**Server API**](/docs/developers/reference/http-api/) — the HTTP / WebSocket surface that `folio serve` exposes

Current dev uses the source installation below from the repository root. With the 1.7.x modular family, bare `deeptutor` supplies core chat/SDK; add feature modules or `[full]` for the broader commands. Inspect `folio module list` and `folio plugin list` before using optional capabilities.

## Quick tour

```bash
# Install (one of the paths from Get Started)
python -m pip install -r requirements/full.txt
python -m pip install -e . --no-deps

# Configure
folio init

# Interactive chat
folio chat

# Single-turn, agent-style
folio run deep_solve "Find the derivative of sin(x²)" --tool reason --format json

# Manage knowledge bases
folio kb create physics --doc chapter1.pdf
folio kb search physics "What is angular momentum?"

# Run a Partner
folio partner create my-bot --soul "Socratic math tutor"

# Inspect three-layer memory
folio memory show L3
```

## Why CLI-first?

The terminal experience is **the same experience an AI agent gets**. When you write a turn in `folio chat`, the underlying turn schema (`TurnRequest`) is identical to what Claude Code or Codex would send if you handed them `SKILL.md`.

This means:

- Core learning flows can be driven from the terminal; browser-only editing and admin screens expose their state through the Web UI / API
- `folio run --format json` emits one JSON event per line; data-inspection commands such as `kb list`, `kb search`, `session show`, and `notebook show` also expose JSON where implemented
- Sessions persist across turns — you can switch between Web, REPL, and one-shot `run` calls and resume where you left off
- The CLI is the best automation entry point for turns, KBs, sessions, notebooks, memory, Partners, config inspection, plugins, providers, and Books

## Top-level command map

| Group | What it does | Most-used |
|-------|--------------|-----------|
| `folio init` | Guided setup wizard | `folio init --cli` |
| `folio doctor` | Check the workspace is ready to start a session | `folio doctor --online` |
| `folio start` | Launch backend + frontend together | `folio start` |
| `folio serve` | Backend only (FastAPI on `:8001`) | `folio serve --host 0.0.0.0` |
| `folio chat` | Interactive REPL | `folio chat --kb physics` |
| `folio run` | One-shot capability turn | `folio run deep_solve "..."` |
| `folio kb` | Knowledge Base management | `folio kb create / list / search` |
| `folio skill` / `skills` | Skill library and hub installs | `folio skill search / install / list` |
| `folio session` | Session inspection | `folio session list / show <id>` |
| `folio notebook` | Notebook records | `folio notebook create / add-md` |
| `folio memory` | Three-layer memory store | `folio memory show L3` |
| `folio partner` | Partner lifecycle | `folio partner create / start / stop` (`create` writes config and starts it) |
| `folio config` | View runtime configuration | `folio config show` |
| `folio module` | Inspect and change optional modules | `folio module list / enable / disable` |
| `folio plugin` | Capability / tool registry | `folio plugin list` |
| `folio config providers` | Provider auth flows | Settings |
| `folio book` | Knowledge Books (Guided Learning) | `folio book list / health` |

See [**Commands**](/docs/developers/reference/cli/) for the full reference.

## Two modes of use

### Mode 1 — Interactive

For exploratory, multi-turn work, drop into the REPL:

```text
$ folio chat --kb physics
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Folio CLI                                                  ┃
┃ Type a message. /quit /tool /cap /kb /history /show /refs     ┃
┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛
[dim]session=(new) capability=chat tools=[] kb=[physics] history=[] notebook_refs=[] language=en config={}[/]
You> Explain the chain rule with a worked example
```

Full guide: [**Interactive REPL**](/docs/developers/guides/repl/).

### Mode 2 — Agent-style one-shot

For automation, CI, or AI-agent harnesses, use `folio run`:

```bash
folio run deep_solve "Find the eigenvalues of [[4,1],[2,3]]" \
  --tool reason \
  --format json | jq -r 'select(.type == "result") | .metadata.response // empty'
```

Each JSON line is one event — `stage_start`, `content`, `tool_call`, `tool_result`, `thinking`, `done`. You can pipe these into a downstream agent or extract the final answer with `jq`.

Full guide: [**Agent handoff**](/docs/developers/guides/agent-handoff/).

## Where state lives

Every CLI command operates against the same workspace as the Web UI. By default, runtime data lives under `data/` in the directory where you launch Folio. Override the workspace root with `DEEPTUTOR_HOME=/path`, `folio init --home /path`, or `folio start --home /path`.

## Help is always one flag away

Every command supports `--help`:

```text
$ folio --help

 Usage: folio [OPTIONS] COMMAND [ARGS]...

 Folio CLI – agent-first interface for capabilities, tools, and knowledge.

╭─ Commands ───────────────────────────────────────────────────────────────────╮
│ doctor     Check whether Folio is ready to start a session.              │
│ init       Create or update data/user/settings for this workspace.           │
│ run        Run any capability in a single turn (agent-first entry point).    │
│ start      Launch backend + frontend together. Source installs default to    │
│            production.                                                       │
│ serve      Start the Folio API server.                                   │
│ partner    Manage partners (IM-connected companions).                        │
│ chat       Interactive chat REPL.                                            │
│ kb         Manage knowledge bases.                                           │
│ skill      Manage skills and install from hubs (ClawHub, …).                 │
│ skills     Manage skills and install from hubs (ClawHub, …).                 │
│ memory     View and manage lightweight memory.                               │
│ plugin     List plugins.                                                     │
│ config     Inspect configuration.                                            │
│ session    Manage shared sessions.                                           │
│ notebook   Manage notebooks and imported markdown records.                   │
│ provider   Manage provider OAuth login.                                      │
│ book       Manage interactive Books (BookEngine).                            │
╰──────────────────────────────────────────────────────────────────────────────╯
```

And every subcommand:

```text
$ folio run --help
$ folio kb create --help
$ folio partner start --help
```
