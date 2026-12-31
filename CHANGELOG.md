# Changelog

## [0.3.1] - 2026-12-31
### Fixed
- Writes to protected paths through `Path.open`, `Path.write_text`, `Path.write_bytes` and `io.open` no longer persist during a session (#42). In 0.3.0 only the builtin `open` was intercepted, so these writes reached the disk. Write, append, exclusive and update modes are covered, in text and binary. Reads are not affected.
- `open` with a `bytes` path to a protected file is now blocked.
- Sessions that overlap may stop in any order. Stopping the outer one first used to unblock the inner one and could leave the process with a broken `open`.
- `HindsightAdapter` now enters and exits the released client's task-local `suspend_retains()` context manager instead of expecting a `retain_suspended` boolean (#34). In 0.3.0 the adapter raised `AttributeError` with the released `hindsight-client`. It needs `hindsight-client` 0.10.1 or newer.
### Changed
- Code that writes a temporary file inside a protected directory with `Path.open`, `Path.write_text`, `Path.write_bytes` or `io.open` and then moves it into place now raises `FileNotFoundError`, because the temporary file is never created. The builtin `open` already behaved this way.
### Still not covered
- `os.open` is still not intercepted: a write through it to a protected path is kept.
- The same is true of `io.FileIO`, `Path.touch`, the `tempfile` module, `bz2` and `tarfile`, a custom `opener` that opens a different file, moves and renames into a protected path, creating directories, deleting files, `sqlite3` and other C extensions, subprocesses, files or `open` references obtained before the session, and other letter cases of a protected name on a case-insensitive filesystem. README "Limitations" explains them, and tests pin the main ones.

## [0.3.0] - 2026-09-11
### Added
- `HindsightAdapter` and `CrewAIAdapter` (`forgetted.adapters.native`): drive each framework's own read-only flag (`retain_suspended` / `read_only`) for the window and restore the prior value on exit (#30).
### Fixed
- Native adapter `disable()`/`enable()` transitions are atomic under concurrent calls (#31).
### Changed
- Test suite documents that nested (LIFO) sessions work; the remaining known limitation is an out-of-order stop of overlapping sessions.

## [0.2.2] - 2026-08-04
### Fixed
- Bind PyPI publishing to the release tag and validate source and built-package integrity before upload.

## [0.2.0] - 2026-03-22
### Added
- Mem0Adapter for blocking vector DB writes during incognito sessions
- `ForgetSession` context manager with checkpoint/restore lifecycle
- Adapter registry for custom persistence layers
- 99 tests covering all adapters and edge cases

## [0.1.0] - 2026-03-15
### Added
- Initial release
- File-based write interception via `builtins.open` patch
- Memory file and session log blocking
