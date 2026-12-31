<div align="center">
  <h1 align="center">🫥 forgetted</h1>
  <p>A small Python library that gives AI agents selective memory governance: inside a context-managed window, ordinary writes to protected memory files are dropped, while reading them still works.</p>
  <p>forgetted is developed by <a href="https://hermes-labs.ai">Hermes Labs</a>.</p>
  <p>Hermes Labs is an agentic infrastructure company building the reliability layer for autonomous systems.</p>
  <p align="center">
    <a href="https://pypi.org/project/forgetted/"><img src="https://img.shields.io/pypi/v/forgetted" alt="PyPI"></a>
    <a href="https://pypi.org/project/forgetted/"><img src="https://img.shields.io/pypi/dm/forgetted" alt="Downloads"></a>
    <a href="https://github.com/hermes-labs-ai/forgetted"><img src="https://img.shields.io/github/stars/hermes-labs-ai/forgetted" alt="Stars"></a>
    <a href="https://github.com/hermes-labs-ai/forgetted/blob/main/LICENSE"><img src="https://img.shields.io/pypi/l/forgetted" alt="License"></a>
    <a href="https://pypi.org/project/forgetted/"><img src="https://img.shields.io/pypi/pyversions/forgetted" alt="Python"></a>
    <a href="https://github.com/hermes-labs-ai/forgetted/actions/workflows/ci.yml"><img src="https://github.com/hermes-labs-ai/forgetted/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  </p>
</div>

---

**Your AI agent remembers everything. Now it doesn't have to.**

**forgetted** is a small Python library that gives AI agents selective memory governance: inside a context-managed window, writes to memory files, session logs and deliverables made through Python's `open`, `io.open` and `Path.open` (which includes `Path.write_text` and `Path.write_bytes`) are dropped. Opening those files only for reading still works. Adapters do the same for mem0, Hindsight and CrewAI.

Other ways of saving are not stopped: databases, subprocesses, logging set up before the window, and files moved into place. Read [Limitations](#limitations) before you use it for a sensitive conversation.

> Traditional incognito is all-or-nothing: no past, no future, fully isolated.
> **forgetted** keeps memory readable and drops the writes it covers for the duration of a window.

```python
from forgetted import ForgetSession

with ForgetSession("/path/to/workspace"):
    agent.chat("this conversation never happened")
# ↑ Writes through `open()`, `io.open()` and `Path.open()` to protected workspace
#    paths do not persist. `os.open` and other routes still do: see Limitations.
#    Add an adapter for mem0 or another persistence layer; reads still work.
```

## Why?

AI agents write everything: memory files, session logs, vector embeddings, deliverables. Sometimes you need context without consequences:

- 💬 **Sensitive conversations** that shouldn't go into the agent's memory files
- 🧪 **Experiments** you don't want polluting your agent's knowledge base
- 🔒 **Client data** that shouldn't go into the agent's notes
- 🤔 **Brainstorming** that shouldn't bias future responses

**forgetted** is not a prompt. It's software that wraps the agent's persistence layer: covered writes are dropped, read-only access still works, and normal saving is back afterwards.

## Install

```bash
pip install forgetted
```

## Quick Start

### Simple (file-level protection)

```python
import tempfile
from pathlib import Path

from forgetted import ForgetSession

with tempfile.TemporaryDirectory() as workspace_str:
    workspace = Path(workspace_str)
    (workspace / "memory").mkdir()
    notes = workspace / "memory" / "notes.md"

    # Inside the window, writes through `open()` to protected paths
    # (memory/, DELIVERABLES.md, *.jsonl) are dropped. Read-only access is never blocked.
    with ForgetSession(str(workspace)):
        with open(notes, "w") as f:
            f.write("this conversation never happened")

    print(notes.exists())  # False — the write was intercepted

    # After the window, writes persist normally again.
    with open(notes, "w") as f:
        f.write("this one is remembered")

    print(notes.read_text())  # this one is remembered
```

### With vector DB protection

```python
from forgetted import ForgetSession
from forgetted.adapters.mem0 import Mem0Adapter

session = ForgetSession(
    workspace="/path/to/workspace",
    adapters=[Mem0Adapter(memory_instance, user_id="roli")],
)
session.start(checkpoint_summary="Discussing API design")
# ... mem0 add() and update() on this instance do nothing; so do covered file writes ...
session.stop()  # restores add() and update()
```

### With framework-native read-only switches

`HindsightAdapter` and `CrewAIAdapter` don't patch framework methods. Hindsight
uses the client's task-local `suspend_retains()` context manager; CrewAI's adapter
sets and restores its `read_only` flag.

```python
from forgetted import ForgetSession
from forgetted.adapters import CrewAIAdapter, HindsightAdapter

session = ForgetSession(
    workspace="/path/to/workspace",
    adapters=[
        HindsightAdapter(hindsight_client),
        CrewAIAdapter(crew_memory),
    ],
)
session.start()
# ... Hindsight's retain methods send nothing, and CrewAI's memory is read-only ...
session.stop()  # restores each layer's prior setting
```

`HindsightAdapter` requires a Hindsight client exposing `suspend_retains()`;
`CrewAIAdapter` requires a CrewAI memory exposing `read_only`. Each raises
`AttributeError` at construction if its API is missing, so an unsupported
version fails loudly instead of silently not blocking.

Hindsight's suspension belongs to the thread or async task that starts the session.
Start and stop the session in the same one. Retains from other threads, and calls to
the client's low-level `memory` and `files` APIs, are still sent.

CrewAI status (verified 2026-09-11): `crewai` 1.15.21 on PyPI exposes
`Memory.read_only`, so `CrewAIAdapter` blocks `remember()`/`remember_many()` with a
released CrewAI; that release still writes access times on `recall()` and allows
`update()` under `read_only` (fixed upstream in the still-open
[crewAIInc/crewAI#7367](https://github.com/crewAIInc/crewAI/pull/7367)).
`hindsight-client` 0.10.1 includes the task-local `suspend_retains()` context
manager added in [vectorize-io/hindsight#4285](https://github.com/vectorize-io/hindsight/pull/4285)
(merged upstream Sep 15, 2026 and released to PyPI Sep 21, 2026).

### Trigger detection (for chat agents)

```python
from forgetted import is_forget_trigger, ForgetSession

if is_forget_trigger(user_message):  # "/forget", "off the record", etc.
    with ForgetSession(workspace):
        handle_conversation()
```

## What Gets Blocked

| Layer | How | Status |
|---|---|---|
| Memory files (`memory/*.md`) | `open` / `io.open` / `Path.open` patch | ✅ Blocked |
| Deliverables / audit logs | `open` / `io.open` / `Path.open` patch | ✅ Blocked |
| Session logs (`*.jsonl` in the workspace) | `open` / `io.open` / `Path.open` patch. With `session_id` and `agents_dir`, an existing log is moved to the trash or renamed to `.jsonl.deleted` on exit; its content is not erased | ✅ Blocked |
| mem0 / semantic memory | Method patch on `add`/`update` | ✅ Blocked |
| Hindsight | Task-local `suspend_retains()` context manager | ✅ Available in `hindsight-client` 0.10.1+ |
| CrewAI memory | Framework-native `read_only` flag | ✅ Blocked |
| Any custom persistence | Write your own adapter | 🔌 Extensible |

## How It Works

**forgetted** uses a layered defense:

1. **`FileWriteAdapter`** (always on) — patches `builtins.open`, `io.open` and `Path.open` to intercept writes to protected paths. Returns no-op file handles, so the write itself does not raise. Code that then needs a real file can raise: see [Limitations](#limitations). It also refuses to move a file whose write was dropped.

2. **`Mem0Adapter`** (opt-in) — patches `memory.add()` and `memory.update()` during the window. With mem0 1.x, cleanup afterwards also deletes the memories mem0 lists as created between the start of the window and the moment writes are restored. A memory whose time is missing or unclear is kept. Cleanup can keep a memory created just after the session's start or just before its end, because it deletes only what clearly falls inside. The margin is at most one second, or one minute if the stored time is a whole minute. mem0 2.x refuses that query, so nothing is deleted there.

3. **`HindsightAdapter`** / **`CrewAIAdapter`** (opt-in) — enter the client's task-local `suspend_retains()` scope or set CrewAI's `read_only` flag for the window, then exit the scope or restore the flag. No patching or cleanup sweep is needed.

4. **`ForgetSession`** orchestrates everything: checkpoint → disable adapters → run conversation → enable adapters → cleanup → move the session log away (if configured).

Opening a file only for reading is **never** blocked. Update modes such as `r+` and `a+` are blocked and read as empty.

## Write Your Own Adapter

Any persistence layer can be controlled:

```python
from forgetted.adapters.base import PersistenceAdapter

class RedisAdapter(PersistenceAdapter):
    name = "redis"

    def disable(self):
        self._client.config_set("save", "")
        self._active = True

    def enable(self):
        self._client.config_set("save", "3600 1")
        self._active = False

    def cleanup(self):
        for key in self._window_keys:
            self._client.delete(key)

    @property
    def is_active(self): return self._active
```

Register it: `ForgetSession(workspace, adapters=[RedisAdapter(client)])`

`disable()` must not wait for another thread that starts or stops the same session.

## Trigger Phrases

Built-in detection for natural-language triggers:

| Trigger | Example |
|---|---|
| `/forgetted` | "/forgetted" |
| `/forget` | "/forget" |
| `forget this` | "hey, forget this conversation" |
| `off the record` | "let's go off the record" |
| `forgetted mode` | "enable forgetted mode" |
| `don't remember this` | "don't remember this" |

## Architecture

```
┌─────────────────────────────────────────┐
│           ForgetSession                  │
│  (orchestrator — context manager)        │
├─────────────────────────────────────────┤
│  ┌──────────────┐  ┌──────────────┐     │
│  │ FileWrite    │  │ Mem0         │     │
│  │ Adapter      │  │ Adapter      │ ... │
│  │ (safety net) │  │ (opt-in)     │     │
│  └──────────────┘  └──────────────┘     │
├─────────────────────────────────────────┤
│  checkpoint → disable → conversation    │
│  → enable → cleanup → move log away     │
└─────────────────────────────────────────┘
```

## What This Really Is

This is not a UX toggle. It's a **memory governance primitive**.

Like git: you branch, but you never merge back. The conversation exists in context, and the writes it makes to the agent's memory files through the covered functions are dropped. What it saves in other ways stays: see [Limitations](#limitations).

> *"I want context… but I don't want consequences."*

## Tested

More than 200 tests, including an adversarial suite:
- ✅ Write blocking via `open`, `io.open`, `Path.open` and `Path.write_text`/`write_bytes` (modes `w`/`a`/`x`/`r+`/`w+`, text and binary, links that point into `memory/`)
- ✅ Trigger detection (no false positive on "I'm so forgetful today", etc.)
- ✅ Adapter error isolation (one failing adapter doesn't break others)
- ✅ Exception safety (cleanup runs even if the conversation crashes)
- ✅ Idempotency (double-start, stop-before-start, double-stop all safe; a session entered twice ends at the last exit)
- ✅ Overlapping sessions, in one thread and in several
- ✅ A dropped write followed by a move does not replace good data with an old file

The write routes that still persist are listed under [Limitations](#limitations), and the main ones are pinned by [adversarial tests](tests/test_adversarial.py).

## Threat Model

**What forgetted blocks:** Writes that go through `open`, `io.open` or `Path.open` (which includes `Path.write_text` and `Path.write_bytes`) to protected workspace paths (`memory/`, `DELIVERABLES.md`, `*.jsonl`), plus mem0 `add`/`update` when the Mem0Adapter is registered.

**What forgetted does NOT block:** LLM API provider logs, network telemetry, OS-level forensics, and writes that take another route to the disk (see [Limitations](#limitations)). It is a convenience layer for agent-controlled persistence, not a security or containment boundary.

**What you can rely on, within that scope:** writes routed through those three functions to protected paths are intercepted and return no-op handles, so their content does not reach those files. This is done in software, not by a prompt instruction.

## Limitations

forgetted is a software convenience layer, not a security boundary. Grounded in the code and the [adversarial tests](tests/test_adversarial.py), it does **not**:

- **Catch writes that do not pass a protected file path to `open`, `io.open` or `Path.open`.** Each of these still takes effect:
  - `os.open`, and `open()` or `os.fdopen()` on a file descriptor. This includes `Path.touch` and `tempfile.mkstemp`.
  - `tempfile.NamedTemporaryFile`, also inside `memory/` or with a `.jsonl` suffix, and moving that file into place afterwards.
  - `open()` with a custom `opener` that opens a different file from the path it was given, for example one that uses `dir_fd`.
  - `io.FileIO`.
  - Changes made without opening a file: moving, renaming or linking into a protected path (`os.replace`, `Path.rename`, `shutil.move`, `os.link`, `os.symlink`), `os.truncate`, creating directories, and deleting files.
  - C extensions such as `sqlite3` and `dbm` (also used by `shelve`), and subprocesses.
  - Logging set up before the window. A `logging.FileHandler` keeps saving messages, also with `delay=True` when it has not opened its file yet.
  - Any other file handle opened before the window.
  - A reference to `open` taken before the window, for example by `from io import open`. The standard library's `bz2` and `tarfile` hold one.
- **Follow `memory/` out of the workspace.** If `memory/`, or a file in it, is a link to a place outside the workspace, writes to it are saved.
- **Match other letter cases.** On a case-insensitive filesystem (the macOS and Windows default), `MEMORY/notes.md` reaches the same file as `memory/notes.md` but is not recognized as protected.
- **Erase data written before the window opened.** It governs writes during the window only. This includes a session log that already exists: on exit it is moved to the trash or renamed to `.jsonl.deleted`, and only if you gave `session_id` and `agents_dir`.
- **Block reads.** By design. This means read-only access: a protected file opened with `r+` or `a+` reads as empty.
- **Bring dropped handles back to life.** A protected file or log handler opened during the window keeps discarding writes after it ends. Close and reopen it.
- **Intercept writes outside the declared workspace path.**
- **Block network calls, API calls, or external tool use.**
- **Keep every program from raising.** A blocked write creates no file, so code that then needs that file fails:
  - `f.fileno()`, which `os.fsync` needs, raises `io.UnsupportedOperation`, and `f.name` raises `AttributeError`.
  - `shutil.copy` into `memory/` raises `FileNotFoundError`.
  - Writing a temporary file in `memory/` and then moving it raises `FileNotFoundError`. If an older file with that name exists, or a link with that name, the move raises `forgetted.DroppedWriteError` and both files stay as they are. This holds for `os.replace`, `os.rename`, `Path.replace`, `Path.rename`, `Path.move` and `shutil.move`. It ends with the session, and it does not check files inside a folder that is moved.
  - The check does not see a move function imported before the session, for example by `from os import replace`, or a file whose parent folder was renamed after the dropped write. In those cases the old file can still replace good data.
  - If your code deletes the old file before it moves the new one, the old file is lost. Save such files outside the session.
- **Make a second `stop()` wait.** `is_active` is false as soon as a session starts to stop. If another thread calls `stop()` meanwhile, that call returns at once, possibly before writes are restored and cleanup is finished. A `start()` from another thread waits. An adapter's `enable()` or `cleanup()` must not start its own session: that raises `RuntimeError`.
- **Untangle mem0 sessions that overlap.** Two sessions with a `Mem0Adapter` on the same memory must stop in reverse order. Otherwise mem0 writes come back too early, and stay blocked after the last session. Do not share one adapter object between two sessions.
- **Defend against an adversary inspecting LLM-provider logs, network traffic, or raw disk forensics.**

For the full machine-readable behavior contract, see [`INTENT.md`](INTENT.md).

If forgetted is useful to you, please [star the repo](https://github.com/hermes-labs-ai/forgetted) — it helps others find it.

## More from Hermes Labs
- [lintlang](https://github.com/hermes-labs-ai/lintlang) — Static analysis for AI agent tool descriptions and workflows.
- [little-canary](https://github.com/hermes-labs-ai/little-canary) — Prompt injection detection through a powerless sacrificial model.
- [fidelis](https://github.com/hermes-labs-ai/fidelis) — Semantic memory for long-running agents with local retrieval.
- [hermeneutic](https://github.com/hermes-labs-ai/hermeneutic) — Detect recurring AI drift from correction history.
- [zer0dex](https://github.com/hermes-labs-ai/zer0dex) — Local agent recall without burdening the context window.
- [claude-plugins marketplace](https://github.com/hermes-labs-ai/claude-plugins) — Plugin system for Claude Code extensibility.

Browse the [open-source catalog](https://hermes-labs.ai/open-source) or contact [roli@hermes-labs.ai](mailto:roli@hermes-labs.ai).

## License

[Apache-2.0](LICENSE) — Hermes Labs
