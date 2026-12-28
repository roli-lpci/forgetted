# CLAUDE.md — Agent Instructions for forgetted

## What this project is

`forgetted` is a Python package that gives AI agents selective memory governance.
It blocks writes to persistence layers during a "forgetted window" while keeping
reads working normally. The agent has full context but can't write new context.

## Which document wins

If these documents disagree, follow this priority order and correct the one that is out of date:

1. `AGENTS.md` "Boundaries": what to always do, ask about first and never do. An approval covers the current task only
2. `INTENT.md`: the behavior contract
3. `README.md` "Limitations": the full list of writes that are not caught
4. This file, which is a summary

## Architecture

```
forgetted/
├── __init__.py          # Package exports, version
├── trigger.py           # Detect forgetted activation in user messages
├── guard.py             # ForgetGuard — patches builtins.open, io.open and Path.open
├── checkpoint.py        # Save/load resumption files
├── cleaner.py           # Find and delete session logs
├── session.py           # ForgetSession — orchestrator (main entry point)
└── adapters/
    ├── base.py          # PersistenceAdapter ABC
    ├── file_write.py    # Wraps ForgetGuard as adapter
    ├── mem0.py          # mem0 semantic memory adapter (method patch on add/update)
    └── native.py        # HindsightAdapter / CrewAIAdapter — use the framework's own read-only switch
```

## Key design decisions

1. **The `open` / `io.open` / `Path.open` patch** is the safety net under the other adapters
2. **Adapter pattern** for extensibility — each persistence layer registers separately
3. **No-op returns** instead of raising — agent code doesn't crash, writes silently vanish
4. **ForgetSession.stop() ordering**: enable first → cleanup → delete log (so cleanup code can write)
5. **Idempotent** — double-start, stop-before-start, double-stop are all safe no-ops

## Running tests

```bash
pip install -e ".[dev]"
pytest tests/ -v
```

155 tests. Test files:
- `test_forgetted.py` — core module tests (triggers, guard, checkpoint, cleaner)
- `test_session.py` — ForgetSession orchestrator tests
- `test_adapters.py` — FileWriteAdapter, Mem0Adapter, HindsightAdapter and CrewAIAdapter tests (fake objects, no framework installed)
- `test_adversarial.py` — bypass vectors, false positives, edge cases
- `test_version_consistency.py`: every stated version matches pyproject.toml

## Known limitations (documented in `test_adversarial.py`)

Each of these is asserted as a bypass:
- `os.open()`, and `open()` on a file descriptor; `Path.touch()`
- `open()` with a custom `opener`, including `NamedTemporaryFile` with a `.jsonl` suffix
- `io.FileIO`
- `rename()` into protected paths; creating directories; deleting files
- C extensions such as `sqlite3`; `subprocess` / shell commands
- File handles or `open` references obtained before the window (`bz2` and `tarfile` hold one)
- Other letter cases of a protected name on a case-insensitive filesystem

README.md "Limitations" is the full list. All active guards share one dispatcher per
patched function, so overlapping sessions may stop in any order.

These are acceptable for the threat model:
"Don't let this shape my agent's memory" — not "prevent all possible file I/O."

## Style

- Logging: `logging.getLogger(__name__)`
- Docstrings: Google style
- Tests: pytest fixtures, class grouping, descriptive names
- Emoji: 🫥 for log messages
- Target: Python 3.9+, zero required dependencies
