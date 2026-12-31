# Changelog

## [0.3.1] - 2026-12-31
### Fixed
- Writes to protected paths through `Path.open`, `Path.write_text`, `Path.write_bytes` and `io.open` no longer persist during a session (#42). In 0.3.0 only the builtin `open` was intercepted, so these writes reached the disk. Write, append, exclusive and update modes are covered, in text and binary. Opening a file only for reading works as before.
- `open` with a `bytes` path to a protected file is now blocked.
- File protection of sessions that overlap no longer depends on the order in which they stop. Stopping the outer one first used to unblock the inner one and could leave the process with a broken `open`.
- Sessions may start and stop in several threads. Without a lock, a session could be active but unprotected, with no error.
- Entering the same session object twice no longer ends the session at the inner exit. The last exit ends it. `start()` may still be called twice and needs one `stop()`.
- `is_active` is no longer true while a stopping session already lets writes through, and an adapter's cleanup may wait for another thread that calls `stop()`.
- `Mem0Adapter` cleanup no longer deletes a memory that another thread adds normally while cleanup is running.
- In the usual "write, then move" save, a dropped write no longer lets an older temporary file replace good data (see "Still not covered" for two exceptions). Moving a file or link whose write was dropped in the session raises `forgetted.DroppedWriteError`, and both files stay as they are. This covers `os.replace`, `os.rename`, `Path.replace`, `Path.rename`, `Path.move` and `shutil.move`.
- `HindsightAdapter` now enters and exits the released client's task-local `suspend_retains()` context manager instead of expecting a `retain_suspended` boolean (#34). In 0.3.0 the adapter raised `AttributeError` with the released `hindsight-client`. It needs `hindsight-client` 0.10.1 or newer. Sessions that overlap on one client in the same thread or task share one suspension, which ends when the last of them stops.
### Changed
- Code that writes a temporary file inside a protected directory with `Path.open`, `Path.write_text`, `Path.write_bytes` or `io.open` and then moves it into place now raises `FileNotFoundError`, because the temporary file is never created. The builtin `open` already behaved this way. If an older temporary file with that name exists, the move raises `DroppedWriteError` instead.
- The same applies to other code that uses the blocked file as a real file: `f.fileno()` (needed for `os.fsync`) raises `io.UnsupportedOperation` and `f.name` raises `AttributeError`. A protected file opened with `r+` or `a+` reads as empty. If your code deletes the old file before moving the new one into place, the old file is lost. Save such files outside the session.
- A protected file or log handler opened during a session keeps discarding writes after it ends. Close and reopen it.
- A second `stop()` while another thread is still stopping the session returns at once, possibly before writes are restored and cleanup is finished. Calling `start()` from an adapter's own `enable()` or `cleanup()` during `stop()` raises `RuntimeError`.
### Still not covered
- `os.open` is still not intercepted: a write through it to a protected path is kept.
- The same is true of `io.FileIO`, `Path.touch`, the `tempfile` module, `bz2` and `tarfile`, a custom `opener` that opens a different file, moves and renames into a protected path, creating directories, deleting files, `sqlite3`, `dbm`, `shelve` and other C extensions, subprocesses, logging set up before the session (also with `delay=True`), files or `open` references obtained before it, and other letter cases of a protected name on a case-insensitive filesystem. README "Limitations" explains them, and tests pin the main ones.
- A `memory/` folder, or a file in it, that is a link to a place outside the workspace: writes to it are saved.
- The content of a session log that already exists: on exit it is moved to the trash or renamed to `.jsonl.deleted`, not erased.
- Some moves after a dropped write. The check does not see a move function imported before the session, for example by `from os import replace`, or a file whose parent folder was renamed after the dropped write. In those cases the old file can still replace good data.
- Memories that reach mem0 2.x in another way than the blocked `add` and `update`. With mem0 1.x, cleanup afterwards also deletes the memories mem0 lists as created between the start of the window and the moment writes are restored. A memory whose time is missing or unclear is kept. Cleanup can keep a memory created just after the session's start or just before its end, because it deletes only what clearly falls inside. The margin is at most one second, or one minute if the stored time is a whole minute. mem0 2.x refuses that query, so nothing is deleted there.
- Two sessions with a `Mem0Adapter` on the same memory must still stop in reverse order. Otherwise mem0 writes come back too early, and stay blocked after the last session.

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
