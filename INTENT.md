# forgetted — Intent

A selective memory governance primitive for AI agents. During a bounded session window it drops writes to memory files, session logs and deliverables made through `open`, `io.open` and `Path.open`, and writes through registered adapters. Read-only access continues to work. Other write routes are not stopped; README.md lists them. Intended for developers who need windows that leave the agent's memory files alone — sensitive conversations, client data, experiments — inside an otherwise persistent agent architecture.

## Accepts

- opens and closes a forgetted window via `ForgetSession` context manager or explicit `start()` / `stop()` calls
- blocks file writes to `memory/`, `DELIVERABLES.md`, and `*.jsonl` paths inside the workspace by monkey-patching `builtins.open`, `io.open` and `Path.open`
- returns a no-op `StringIO` or `BytesIO` handle for blocked write attempts; code that then needs a real file (`fileno()`, `name`, a move) can raise
- never blocks read-only access to existing memory; update modes such as `r+` and `a+` are blocked and read as empty
- raises `DroppedWriteError` when code moves a file or link whose write was dropped in the session, and leaves both files as they are; README.md names the moves it does not see
- saves a resumption checkpoint to `memory/forgetted-checkpoint.md` before going dark when `checkpoint_summary` is provided
- consumes the checkpoint on the next `load_checkpoint()` call and deletes it immediately after reading (single-use)
- blocks mem0 `add` and `update` calls during the window via `Mem0Adapter`
- runs a post-window cleanup sweep on each adapter. With mem0 1.x, cleanup afterwards also deletes the memories mem0 lists as created between the start of the window and the moment writes are restored. A memory whose time is missing or unclear is kept. Cleanup can keep a memory created just after the session's start or just before its end, because it deletes only what clearly falls inside. The margin is at most one second, or one minute if the stored time is a whole minute. mem0 2.x refuses that query, so nothing is deleted there.
- moves the session log to the trash, or renames it to `.jsonl.deleted`, after the window if `session_id` and `agents_dir` are provided
- supports additional custom adapters implementing the `PersistenceAdapter` base class
- raises `RuntimeError` if an adapter is added after `start()` has been called
- activates forgetted mode from natural-language trigger phrases (`/forget`, `off the record`, `don't remember this`, etc.) via `is_forget_trigger()`
- lets sessions start and stop in several threads, and ends a session entered twice at its last exit
- reports `is_active` as false before writes are restored; a second `stop()` meanwhile returns at once
- re-enables all adapters before running cleanup so cleanup code can write freely
- continues across all adapters if one adapter raises during disable, enable, or cleanup

## Does not

- intercept writes outside the declared workspace path
- block network calls, API calls, or external agent tool use
- guarantee erasure of data already written before the window opened
- protect against writes that go through none of those functions (e.g., `os.open`, `io.FileIO`, `tempfile`, renames, deletes, C extensions, subprocess); README.md lists them
- delete memories that existed before the forgetted window started
- function as a security boundary — it is a software convenience layer, not a containment primitive
- support `Mem0Adapter` sessions that overlap on the same memory and stop out of order
