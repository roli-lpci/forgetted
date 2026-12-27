# Changelog

## [0.3.1] - 2026-12-27
### Fixed
- Writes to protected paths through `Path.open` and `io.open` no longer persist. In 0.3.0 only the builtin `open` was intercepted, so these writes were kept on every supported Python version.
- `Path.write_text` and `Path.write_bytes` to protected paths no longer persist (#42).
- `open` with a `bytes` path to a protected file is now blocked.
- Stopping overlapping sessions out of order no longer unblocks the session that is still open, and no longer leaves the process with a broken `open`.
- `Mem0Adapter` cleanup works with mem0ai 2.x. It passed a top-level `user_id`, which 2.x rejects, so memories written past the patched methods stayed behind with only a logged warning.
- `Mem0Adapter` cleanup now lists up to 1000 memories instead of mem0's default page (100 in 1.x, 20 in 2.x), and logs a warning when the listing is incomplete.
- `HindsightAdapter` now enters and exits the released client's task-local `suspend_retains()` context manager instead of expecting a `retain_suspended` boolean (#34).
### Changed
- Code that writes a temporary file inside a protected directory with `Path.open`, `Path.write_text`, `Path.write_bytes` or `io.open` and then moves it into place now raises `FileNotFoundError` on every Python version, because the temporary file is never created. In 0.3.0 the write was kept. The builtin `open` already behaved this way.
- On Python 3.10 and later, `tempfile.NamedTemporaryFile` in a protected directory no longer creates a file. With the default `delete=True` it now raises `TypeError` when it closes, even if nothing is moved. With `delete=False`, moving the file afterwards raises `TypeError`. On Python 3.9 it still writes the file.
- Code that uses `tempfile.mkstemp` is not affected: it does not raise, and its file is still kept.
- Test on Python 3.13 and 3.14 as well.
- README, SECURITY and AGENTS list the write routes that still bypass the guard. Project links point to the current repository.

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
