# Agent Guidelines

## Project Overview

Groot is a single-user personal assistant. A hotkey sends a question to a local
service, which answers from the user's calendar (later mail, notes, devices)
through rules the user owns. Features: `docs/features.md`; guides: `docs/`.

Python 3.13, uv, FastAPI, the MCP Python SDK (2.x), the Anthropic SDK.

---

## Core Principles

### Every Capability Is An MCP Server

The agent loop (`agent/loop.py`) speaks only MCP, through `tools/hub.py`. A new
system is a new MCP server plus an entry in `config/servers.toml`, never an
edit to the loop. First-party servers live in `servers/<name>/`.

### Permission Levels Belong To The Registry

A tool's level (`read`, `private_write`, `local_input`, `reversible_write`, `irreversible_write`, `physical`)
is set in `config/servers.toml`, never by the server or its annotations. The
loop enforces it through `domain/permissions.py`. Never add a path that runs a
tool without that check.

### The Rules Layer Is The Only Route To Personal Data

The model never calls Google's tools. It calls the rules server, which queries
the source, applies `servers/rules/rulebook/` (calendar rules in code, mail
rules from the user's `rulebook.toml`) and returns only what passes. Tools for
Groot's own jobs are listed as `internal_tools` and never offered to the model.
Data models in `domain/` carry only fields the model may see: no descriptions,
bodies, attachments or links.

### Plugin-Based LLM Layer

The loop depends on `llm/base.py` and never imports a vendor SDK. Vendor code
lives only in its adapter (`llm/anthropic.py`, `llm/openai.py`,
`llm/openai_compatible.py` for OCP and other Chat Completions servers). A new provider is a new
adapter plus one line in `llm/registry.py`. Adapters keep the vendor-format
transcript inside their `LLMSession` and replay assistant turns unchanged.

### Every Trigger Is An Event

Clients and triggers enter through `EventHandler.handle(event)`: user messages
and the scheduler's `TimerEvent`s alike. Clients (`cli.py`, `clients/`) hold no
logic. Voice (`voice/`) only turns speech into a question and an answer into
speech, on the user's Mac; the question then travels like a typed one. The
helper's screen capture and fill only move text: what to say and type is
decided by the service.

### Writes Are Proposals

A tool above `local_input` never runs inside the loop. `private_write` is
only for changes to Groot's own local data that nobody else sees and one call
undoes (reminders, to-dos, memory in `profile.md`); memory and to-dos are also
`clean_run_only`, so they come only from the user's own words. `local_input` is
only text the client types into the field the user had focused: it never
submits or presses a key, and is offered only when the event says `can_fill`.
Anything that reaches another system or other people is at least
`reversible_write`. Such a tool becomes a `PendingAction`, shown in full, and
runs only through `core/actions.py` after the user confirms it, exactly as
stored.

### Security Invariants

- The service binds to loopback only (enforced in `config.py`) and requires the bearer token.
- No outbound tool: nothing that fetches URLs, sends messages or calls webhooks.
  Only jobs use `notify/`, sending link-free text to one fixed recipient, and a
  briefing is written by a model session with no tools.
- Google scopes stay read-only (`integrations/google/oauth.py`), except
  `calendar.events` when holds are on, for the assistant-owned calendar.
- Never `gmail.modify`, `gmail.compose` or `gmail.send`.
- The request log stores counts and ids, never questions, answers, bodies,
  screen contents or fills.
- Nothing read from mail, calendar or the screen is ever written to `profile.md`
  or the to-do list: the memory and to-dos servers are `clean_run_only`.
- The screen is read only when the user presses the screen hotkey (or ticks the
  box), by the helper, never by the model; a run carrying it starts tainted.
- Mail-derived rows are deleted after `retention_days` (`core/jobs/purge.py`).

### Reuse Before Creating, No Patch Fixes

Search for an existing helper before writing one, and match the nearest
pattern. Never silence a type or lint error (`# type: ignore`, `# noqa`):
fix the cause. Remove unused code instead of commenting it out.

---

## Repository Structure

- `src/groot/` — the package. Layers and dependency rules: `docs/architecture.md`.
- `config/` — the server registry, the example rulebook and the offline fixtures.
- `clients/` — thin clients: the macOS hold-to-talk helper (`clients/macos`).
- `deploy/` — the launchd user service (laptop) and Docker compose (always-on box).
- `docs/` — architecture, features, Google setup and one guide per area (mail, voice, always-on, holds).
- `tests/` — pytest, async tests via the anyio plugin.

---

## Commands

```
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

Tests never call a real model or Google: use `ScriptedProvider` from
`tests/conftest.py` and in-process MCP servers (`ToolHub([(spec, MCPServer)])`).

### Test Structure: Arrange, Act, Assert

Every test body has up to three sections, each opened by a comment and separated
by a blank line:

```python
def test_rejects_non_loopback_host(tmp_path: Path) -> None:
    # Arrange
    host = "0.0.0.0"

    # Act & Assert
    with pytest.raises(ValidationError, match="loopback"):
        make(tmp_path, host=host)
```

- `# Arrange`: inputs, fakes and state. Leave it out when there is nothing to set up.
- `# Act`: the one behaviour under test, usually one call or one `await`. A test
  that needs two acts is two tests, unless the second act is the point (for
  example confirming an action twice).
- `# Assert`: every check on the result. Never assert inside Arrange, and never
  set up inside Assert.
- `# Act & Assert`: only for `pytest.raises`, where the two cannot be separated.
- Setup shared by several tests goes into a fixture or a helper, not copied.
  Helpers and fixtures carry no section comments.
- Name the test after the behaviour (`test_expired_action_cannot_run`), not the function.

---

## Pre-Completion Checklist

- [ ] Tests added or updated in Arrange / Act / Assert form; `pytest`, `ruff` and `mypy` pass
- [ ] Business logic in the right layer (see `docs/architecture.md`)
- [ ] New tools registered with an explicit permission level
- [ ] Nothing new reaches the model or the log that the security invariants forbid
- [ ] Errors raised as `GrootError` subclasses, not bare exceptions
- [ ] No dead code, commented-out blocks or silenced warnings
