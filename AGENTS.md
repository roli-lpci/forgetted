# AGENTS.md — forgetted

## Role
You are working on forgetted, a selective memory governance library for AI agents.
Stack: Python 3.9+, zero required dependencies.

## Commands
```bash
pip install -e ".[dev]"          # Install with dev deps
python -m pytest tests/ -v       # Run tests (155 tests)
```

## Project Structure
```
forgetted/
  __init__.py      — Package exports, version
  trigger.py       — Detect forgetted activation in user messages
  guard.py         — ForgetGuard (patches builtins.open, io.open and Path.open)
  checkpoint.py    — Save/load resumption files
  cleaner.py       — Find and delete session logs
  session.py       — ForgetSession orchestrator
  adapters/
    base.py        — PersistenceAdapter ABC
    file_write.py  — Wraps ForgetGuard as adapter
    mem0.py        — mem0 semantic memory adapter
    native.py      — HindsightAdapter / CrewAIAdapter (framework-native read-only switches)
```

## Testing
- 155 tests. The Hindsight integration test is skipped without `hindsight-client`; the letter-case test is skipped on case-sensitive filesystems
- Tests named `*_bypasses_guard` pin writes that still persist: `os.open` and descriptors, a custom `opener`, `NamedTemporaryFile` with a `.jsonl` suffix, `io.FileIO`, `Path.touch`, creating directories and deleting files, `sqlite3`, subprocesses, handles or `open` references from before the window, `bz2` and `tarfile`, other letter cases. `test_rename_into_protected_path` pins renames. README "Limitations" is the full list; keep it in step with these tests
- Run full suite before any PR that touches core logic

## Boundaries
- Always: run tests before committing
- Ask first: new dependencies, adapter changes. An approval covers the current task only; ask again for the next one
- Never: commit API keys, modify test fixtures without re-running full suite
