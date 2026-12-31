# CLAUDE.md — Agent Instructions for forgetted

## What this project is

`forgetted` is a Python package that gives AI agents selective memory governance.
It drops the writes it covers during a "forgetted window" while read-only access
keeps working. README.md "Limitations" lists the write routes it does not cover.

## Working rules

Each task is independent. Do not carry over instructions or assumptions from earlier tasks unless you are told to.

If instructions conflict, follow this priority order:
1. Never lose a user's data.
2. Never promise more than README.md "Limitations" and the tests show.
3. Follow the style rules below.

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
    └── native.py        # HindsightAdapter / CrewAIAdapter — flip the framework's own read-only flag
```

## Key design decisions

1. **The `open` / `io.open` / `Path.open` patch** is the safety net under the other adapters
2. **Adapter pattern** for extensibility — each persistence layer registers separately
3. **No-op returns** for a blocked `open`; code that then needs a real file can still raise
4. **ForgetSession.stop() ordering**: enable first → cleanup → move the log away (so cleanup code can write)
5. **Idempotent** — double-start, stop-before-start, double-stop are all safe no-ops

## Running tests

```bash
pip install -e ".[dev]"
pytest tests/ -v
```

More than 200 tests. Test files:
- `test_forgetted.py` — core module tests (triggers, guard, checkpoint, cleaner)
- `test_session.py` — ForgetSession orchestrator tests
- `test_adapters.py` — FileWriteAdapter, Mem0Adapter, HindsightAdapter and CrewAIAdapter tests (fake objects, no framework installed)
- `test_adversarial.py` — bypass vectors, false positives, edge cases

## Known limitations (documented in `test_adversarial.py`)

- `os.open()` + `os.write()` bypass (low-level file descriptors) — asserted as a bypass
- `subprocess` / shell commands bypass (outside Python) — asserted as a bypass
- `rename()` into protected paths bypass (filesystem operation) — asserted as a bypass
- `tempfile`, `io.FileIO`, custom openers, C extensions, handles or `open` references from before the
  window, and other letter cases bypass — asserted as a bypass. README.md "Limitations" is the full list.

All active guards share one dispatcher per patched function, so file protection does not depend on the order in which overlapping sessions stop.
`_lock` guards starting and stopping. Do not log while holding it.
Moves are patched only to refuse a file whose write was dropped (`DroppedWriteError`).

These are acceptable for the threat model:
"Don't let this shape my agent's memory" — not "prevent all possible file I/O."

## Style

- Logging: `logging.getLogger(__name__)`
- Docstrings: Google style
- Tests: pytest fixtures, class grouping, descriptive names
- Emoji: 🫥 for log messages
- Target: Python 3.9+, zero required dependencies
