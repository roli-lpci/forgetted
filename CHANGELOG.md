# Changelog

## [0.3.1] - 2026-12-31
### Fixed
- `Path.write_text` and `Path.write_bytes` to protected paths no longer persist during a session (#42). In 0.3.0 these writes reached the disk.
- `HindsightAdapter` now enters and exits the released client's task-local `suspend_retains()` context manager instead of expecting a `retain_suspended` boolean (#34). In 0.3.0 the adapter raised `AttributeError` with the released `hindsight-client`. It needs `hindsight-client` 0.10.1 or newer.
### Still not covered
- `os.open` is still not intercepted: a write through it to a protected path is kept.
- `Path.open` and `io.open` are not intercepted either. Use the builtin `open`, `Path.write_text` or `Path.write_bytes` for writes that must not persist. README "Limitations" names more routes that are not covered.
### Changed
- Tests pin the `Path.open` and `io.open` gaps, and README, SECURITY, INTENT and llms.txt name them.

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
