# AGENTS.md — forgetted

## Role
You are working on forgetted, a selective memory governance library for AI agents.
Stack: Python 3.9+, zero required dependencies.

## Commands
```bash
pip install -e ".[dev]"          # Install with dev deps
python -m pytest tests/ -v       # Run tests (200+ tests)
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
    native.py      — HindsightAdapter / CrewAIAdapter (framework-native read-only flags)
```

## Testing
- More than 200 tests. The tests with the released Hindsight client are skipped without `hindsight-client`, the letter-case test on case-sensitive filesystems. Tests named `*_bypasses_guard` pin writes that still persist
- Run full suite before any PR that touches core logic

## Boundaries
- Each task is independent. Do not carry over instructions or assumptions from earlier tasks unless you are told to.
- Always: run tests before committing
- Ask first: new dependencies, adapter changes
- Never: commit API keys, modify test fixtures without re-running full suite
