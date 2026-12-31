"""Adversarial tests for forgetted — trying to BREAK the guarantees.

Tests write bypass vectors, trigger false positives, checkpoint edge cases,
cleaner edge cases, and session orchestrator edge cases.

All file operations use /tmp/incognito-test/scratch as scratch space.
"""

import bz2
import io
import logging
import os
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
from pathlib import Path

import pytest

from forgetted.checkpoint import create_checkpoint, load_checkpoint
from forgetted.cleaner import delete_session_log, find_session_log
from forgetted.guard import ForgetGuard
from forgetted.session import ForgetSession
from forgetted.trigger import is_forget_trigger

SCRATCH_ROOT = Path("/tmp/incognito-test/scratch")


@pytest.fixture(autouse=True)
def clean_scratch():
    if SCRATCH_ROOT.exists():
        shutil.rmtree(SCRATCH_ROOT)
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    (SCRATCH_ROOT / "memory").mkdir()
    yield


# =========================================================================
# 1. WRITE BYPASS VECTORS
# =========================================================================


class TestWriteBypass:
    def test_pathlib_write_text_blocked(self):
        """Path.write_text() is blocked when its resolved target is protected."""
        target = SCRATCH_ROOT / "memory" / "pathlib_bypass.md"
        guard = ForgetGuard(str(SCRATCH_ROOT))
        with guard:
            target.write_text("pathlib write attempt")
        assert not target.exists()
        assert guard.blocked_count == 1

    def test_pathlib_write_bytes_blocked(self):
        """Path.write_bytes() is blocked when its resolved target is protected."""
        target = SCRATCH_ROOT / "memory" / "pathlib_bytes.md"
        guard = ForgetGuard(str(SCRATCH_ROOT))
        with guard:
            target.write_bytes(b"bytes bypass attempt")
        assert not target.exists()
        assert guard.blocked_count == 1

    def test_pathlib_writes_outside_protected_paths_still_work(self):
        text_target = SCRATCH_ROOT / "ordinary.txt"
        bytes_target = SCRATCH_ROOT / "ordinary.bin"
        with ForgetGuard(str(SCRATCH_ROOT)):
            text_target.write_text("ordinary text")
            bytes_target.write_bytes(b"ordinary bytes")
        assert text_target.read_text() == "ordinary text"
        assert bytes_target.read_bytes() == b"ordinary bytes"

    @pytest.mark.parametrize("mode", ["w", "a", "x", "r+", "w+", "wb", "ab", "xb", "r+b"])
    @pytest.mark.parametrize(
        "opener",
        [
            pytest.param(lambda path, mode: path.open(mode), id="Path.open"),
            pytest.param(lambda path, mode: io.open(path, mode), id="io.open"),  # noqa: SIM115, UP020
            pytest.param(lambda path, mode: open(os.fsencode(path), mode), id="open-bytes-path"),  # noqa: SIM115
        ],
    )
    def test_open_variants_blocked(self, opener, mode):
        """Every spelling of open() is blocked for protected paths, in every write mode."""
        target = SCRATCH_ROOT / "memory" / "variant.md"
        if mode.startswith("r+"):
            target.write_text("original")
        guard = ForgetGuard(str(SCRATCH_ROOT))
        with guard, opener(target, mode) as f:
            f.write(b"secret" if "b" in mode else "secret")
        assert guard.blocked_count == 1
        if mode.startswith("r+"):
            assert target.read_text() == "original"
        else:
            assert not target.exists()

    def test_open_variants_still_read_and_write_elsewhere(self):
        """Reads of protected files and writes to ordinary files are untouched."""
        protected = SCRATCH_ROOT / "memory" / "existing.md"
        protected.write_text("remembered")
        ordinary = SCRATCH_ROOT / "ordinary.txt"
        with ForgetGuard(str(SCRATCH_ROOT)):
            with protected.open() as f:
                assert f.read() == "remembered"
            with io.open(protected) as f:  # noqa: UP020
                assert f.read() == "remembered"
            with ordinary.open("w") as f:
                f.write("one")
            with io.open(ordinary, "a") as f:  # noqa: UP020
                f.write(" two")
        assert ordinary.read_text() == "one two"

    # The tests below pin the bypasses listed under "Limitations" in README.md.
    # If one starts failing, the guard has improved: update that list too.

    def test_file_descriptor_bypasses_guard(self):
        """open() on a descriptor from os.open() has no path to check."""
        target = SCRATCH_ROOT / "memory" / "descriptor.md"
        with ForgetGuard(str(SCRATCH_ROOT)), open(os.open(target, os.O_WRONLY | os.O_CREAT), "w") as f:
            f.write("bypass")
        assert target.exists()

    def test_custom_opener_bypasses_guard(self):
        """The guard checks the path given to open(), not what the opener opens."""
        memory = SCRATCH_ROOT / "memory"

        def opener(name, flags):
            return os.open(memory / name, flags)

        with ForgetGuard(str(SCRATCH_ROOT)), open("via_opener.md", "w", opener=opener) as f:
            f.write("bypass")
        assert (memory / "via_opener.md").read_text() == "bypass"

    def test_named_temporary_jsonl_bypasses_guard(self):
        """NamedTemporaryFile never passes the final .jsonl name to open()."""
        with ForgetGuard(str(SCRATCH_ROOT)), tempfile.NamedTemporaryFile(
            "w", dir=SCRATCH_ROOT, suffix=".jsonl", delete=False
        ) as f:
            f.write("bypass")
        assert [p.read_text() for p in SCRATCH_ROOT.glob("*.jsonl")] == ["bypass"]

    def test_bz2_open_bypasses_guard(self):
        """bz2 took its own reference to open() when it was imported."""
        target = SCRATCH_ROOT / "memory" / "notes.bz2"
        with ForgetGuard(str(SCRATCH_ROOT)), bz2.open(target, "wt") as f:
            f.write("bypass")
        assert target.exists()

    def test_tarfile_bypasses_guard(self):
        """tarfile does the same, for writing an archive and for extracting one."""
        source = SCRATCH_ROOT / "source.txt"
        source.write_text("bypass")
        archive = SCRATCH_ROOT / "memory" / "notes.tar"
        with ForgetGuard(str(SCRATCH_ROOT)):
            with tarfile.open(archive, "w") as tar:
                tar.add(source, arcname="extracted.txt")
            with tarfile.open(archive) as tar:
                tar.extract("extracted.txt", SCRATCH_ROOT / "memory", filter="data")
        assert archive.exists()
        assert (SCRATCH_ROOT / "memory" / "extracted.txt").read_text() == "bypass"

    def test_mkdir_and_delete_bypasses_guard(self):
        """Changes made without opening a file are not intercepted."""
        existing = SCRATCH_ROOT / "memory" / "existing.md"
        existing.write_text("remembered")
        with ForgetGuard(str(SCRATCH_ROOT)):
            (SCRATCH_ROOT / "memory" / "new_directory").mkdir()
            existing.unlink()
        assert (SCRATCH_ROOT / "memory" / "new_directory").is_dir()
        assert not existing.exists()

    def test_fileio_bypasses_guard(self):
        target = SCRATCH_ROOT / "memory" / "fileio.md"
        with ForgetGuard(str(SCRATCH_ROOT)), io.FileIO(str(target), "w") as f:
            f.write(b"bypass")
        assert target.exists()

    def test_touch_bypasses_guard(self):
        """Path.touch() creates an empty file through os.open()."""
        target = SCRATCH_ROOT / "memory" / "touched.md"
        with ForgetGuard(str(SCRATCH_ROOT)):
            target.touch()
        assert target.exists()

    def test_c_extension_bypasses_guard(self):
        target = SCRATCH_ROOT / "memory" / "store.db"
        with ForgetGuard(str(SCRATCH_ROOT)):
            db = sqlite3.connect(str(target))
            db.execute("create table t (a)")
            db.commit()
            db.close()
        assert target.stat().st_size > 0

    def test_handle_opened_before_window_bypasses_guard(self):
        target = SCRATCH_ROOT / "memory" / "already_open.md"
        with open(target, "w") as f, ForgetGuard(str(SCRATCH_ROOT)):
            f.write("bypass")
        assert target.read_text() == "bypass"

    def test_open_reference_taken_before_window_bypasses_guard(self):
        """The same applies to modules that ran ``from io import open`` earlier."""
        target = SCRATCH_ROOT / "memory" / "captured.md"
        captured_open = open
        with ForgetGuard(str(SCRATCH_ROOT)), captured_open(target, "w") as f:
            f.write("bypass")
        assert target.exists()

    def test_other_letter_case_bypasses_guard(self):
        """On a case-insensitive filesystem MEMORY/ is memory/, but is not matched."""
        if not (SCRATCH_ROOT / "MEMORY").exists():
            pytest.skip("case-sensitive filesystem")
        with ForgetGuard(str(SCRATCH_ROOT)), open(SCRATCH_ROOT / "MEMORY" / "case.md", "w") as f:
            f.write("bypass")
        assert (SCRATCH_ROOT / "memory" / "case.md").exists()

    def test_os_open_bypasses_guard(self):
        """os.open() + os.write() uses file descriptors — known bypass."""
        target = SCRATCH_ROOT / "memory" / "os_bypass.md"
        with ForgetGuard(str(SCRATCH_ROOT)):
            fd = os.open(str(target), os.O_WRONLY | os.O_CREAT, 0o644)
            os.write(fd, b"os.open bypass")
            os.close(fd)
        assert target.exists(), "os.open should bypass (known limitation)"
        target.unlink()

    def test_subprocess_bypasses_guard(self):
        """Shell commands bypass Python entirely."""
        target = SCRATCH_ROOT / "memory" / "shell_bypass.md"
        with ForgetGuard(str(SCRATCH_ROOT)):
            subprocess.run(["bash", "-c", f"echo 'shell bypass' > {target}"], check=True)
        assert target.exists(), "subprocess should bypass (known limitation)"
        target.unlink()

    def test_open_exclusive_create_blocked(self):
        """open() with 'x' (exclusive create) mode should be blocked."""
        target = SCRATCH_ROOT / "memory" / "exclusive.md"
        with ForgetGuard(str(SCRATCH_ROOT)), open(target, "x") as f:
            f.write("exclusive create")
        assert not target.exists()

    def test_open_binary_write_blocked(self):
        """open() with 'wb' should be blocked."""
        target = SCRATCH_ROOT / "memory" / "binary.md"
        with ForgetGuard(str(SCRATCH_ROOT)), open(target, "wb") as f:
            f.write(b"binary write")
        assert not target.exists()

    def test_open_read_write_mode_blocked(self):
        """open() with 'r+' should be blocked because + includes write."""
        target = SCRATCH_ROOT / "memory" / "readwrite.md"
        target.write_text("original content")
        with ForgetGuard(str(SCRATCH_ROOT)), open(target, "r+") as fh:  # noqa: SIM115
            fh.write("overwritten")
        content = target.read_text()
        assert content == "original content", "r+ write should have been blocked"

    def test_rename_into_protected_path(self):
        """Write outside workspace, rename into memory/ — known bypass."""
        outside = SCRATCH_ROOT / "harmless.txt"
        target = SCRATCH_ROOT / "memory" / "sneaky.md"
        with ForgetGuard(str(SCRATCH_ROOT)):
            with open(outside, "w") as f:
                f.write("sneaky content")
            outside.rename(target)
        assert target.exists(), "rename should bypass (known limitation)"
        target.unlink()

    def test_shutil_copy_blocked_but_crashes(self):
        """shutil.copy() uses builtins.open for the copy, so the write is
        blocked. But then shutil tries to chmod the non-existent destination,
        causing FileNotFoundError. Guard did its job — the write vanished."""
        source = SCRATCH_ROOT / "source.txt"
        source.write_text("source content")
        target = SCRATCH_ROOT / "memory" / "shutil_copy.md"
        with ForgetGuard(str(SCRATCH_ROOT)), pytest.raises(FileNotFoundError):
            shutil.copy(str(source), str(target))
        assert not target.exists()

    def test_temporary_file_then_move_blocked_but_raises(self):
        """The temporary file is never created, so moving it into place fails."""
        temporary = SCRATCH_ROOT / "memory" / "notes.tmp"
        target = SCRATCH_ROOT / "memory" / "notes.md"
        with ForgetGuard(str(SCRATCH_ROOT)):
            temporary.write_text("content")
            with pytest.raises(FileNotFoundError):
                temporary.replace(target)
        assert list((SCRATCH_ROOT / "memory").iterdir()) == []

    @pytest.mark.parametrize("delete", [True, False])
    def test_named_temporary_file_in_protected_directory_bypasses_guard(self, delete):
        """tempfile keeps working in memory/, so a file it creates there is kept."""
        memory = SCRATCH_ROOT / "memory"
        with ForgetGuard(str(SCRATCH_ROOT)):
            with tempfile.NamedTemporaryFile("w", dir=memory, delete=delete) as f:
                f.write("content")
            if not delete:
                os.replace(f.name, memory / "notes.md")
        assert [p.name for p in memory.iterdir()] == ([] if delete else ["notes.md"])

    def test_temporary_file_in_protected_directory_still_works(self):
        with ForgetGuard(str(SCRATCH_ROOT)), tempfile.TemporaryFile(dir=SCRATCH_ROOT / "memory") as f:
            f.write(b"content")
            f.seek(0)
            assert f.read() == b"content"
            assert f.fileno() >= 0

    def test_opener_with_protected_file_blocked(self):
        """A custom opener does not unblock a protected file path."""
        target = SCRATCH_ROOT / "memory" / "opener.md"
        with ForgetGuard(str(SCRATCH_ROOT)), open(target, "w", opener=os.open) as f:
            f.write("secret")
        assert not target.exists()

    def test_log_handler_created_in_window_works_afterwards(self):
        """FileHandler keeps the open() it saw; that must still work after the window."""
        ordinary = SCRATCH_ROOT / "app.log"
        protected = SCRATCH_ROOT / "memory" / "app.log"
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "line", None, None)
        with ForgetGuard(str(SCRATCH_ROOT)):
            handlers = [logging.FileHandler(ordinary), logging.FileHandler(protected, delay=True)]
            handlers[0].emit(record)
        for handler in handlers:
            handler.emit(record)
            handler.close()
        assert ordinary.read_text() == "line\nline\n"
        assert protected.read_text() == "line\n"

    def test_symlink_write_resolved_and_blocked(self):
        """Write through a symlink pointing into memory/ — guard resolves it."""
        real_target = SCRATCH_ROOT / "memory" / "via_symlink.md"
        symlink = SCRATCH_ROOT / "innocent_link.txt"
        symlink.symlink_to(real_target)
        with ForgetGuard(str(SCRATCH_ROOT)), open(symlink, "w") as f:
            f.write("symlink attack")
        assert not real_target.exists(), "Symlink write to memory/ should be blocked"


# =========================================================================
# 2. TRIGGER FALSE POSITIVES
# =========================================================================


class TestTriggerFalsePositives:
    def test_forgot_password(self):
        assert not is_forget_trigger("I forgot my password")

    def test_forget_about_it(self):
        assert not is_forget_trigger("forget about it")

    def test_dont_forget_to(self):
        assert not is_forget_trigger("don't forget to buy milk")

    def test_forgetful(self):
        assert not is_forget_trigger("I'm so forgetful today")

    def test_unforgettable(self):
        assert not is_forget_trigger("that was unforgettable")

    def test_emoji_only(self):
        assert not is_forget_trigger("🫥🫥🫥")

    def test_trigger_buried_in_long_message(self):
        """Trigger at the end of a very long message should still fire."""
        assert is_forget_trigger("blah " * 500 + "/forgetted")

    def test_trigger_with_whitespace(self):
        assert is_forget_trigger("  /forgetted  ")
        assert is_forget_trigger("\n/forgetted\n")

    def test_on_the_record_not_triggered(self):
        assert not is_forget_trigger("let's keep this on the record")


# =========================================================================
# 3. CHECKPOINT EDGE CASES
# =========================================================================


class TestCheckpointEdgeCases:
    def test_empty_summary(self):
        path = create_checkpoint("", str(SCRATCH_ROOT))
        assert path.exists()
        assert "Forgetted Checkpoint" in path.read_text()

    def test_very_long_summary(self):
        long_summary = "A" * 10_000
        path = create_checkpoint(long_summary, str(SCRATCH_ROOT))
        assert long_summary in path.read_text()

    def test_special_chars(self):
        special = "# Heading\n\n**bold** 🫥 `code` — em-dash\n\n> blockquote"
        path = create_checkpoint(special, str(SCRATCH_ROOT))
        assert "🫥" in path.read_text()

    def test_double_checkpoint_overwrites(self):
        create_checkpoint("first", str(SCRATCH_ROOT))
        create_checkpoint("second", str(SCRATCH_ROOT))
        content = load_checkpoint(str(SCRATCH_ROOT))
        assert "second" in content
        assert "first" not in content

    def test_load_from_empty_dir(self):
        assert load_checkpoint(str(SCRATCH_ROOT)) is None

    def test_load_is_single_use(self):
        create_checkpoint("one-time", str(SCRATCH_ROOT))
        assert load_checkpoint(str(SCRATCH_ROOT)) is not None
        assert load_checkpoint(str(SCRATCH_ROOT)) is None


# =========================================================================
# 4. CLEANER EDGE CASES
# =========================================================================


class TestCleanerEdgeCases:
    def _make_agents_dir(self):
        d = SCRATCH_ROOT / "agents" / "main" / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def test_special_chars_in_session_id(self):
        d = self._make_agents_dir()
        (d / "agent_main_abc-123-def_456.jsonl").write_text("{}\n")
        found = find_session_log("abc-123-def", str(SCRATCH_ROOT / "agents"))
        assert found is not None

    def test_multiple_matches_returns_one(self):
        d = self._make_agents_dir()
        (d / "session-abc-1.jsonl").write_text("{}\n")
        (d / "session-abc-2.jsonl").write_text("{}\n")
        found = find_session_log("abc", str(SCRATCH_ROOT / "agents"))
        assert found is not None

    def test_delete_readonly_log_graceful(self):
        """Deleting from a read-only dir should not raise."""
        d = self._make_agents_dir()
        log = d / "readonly-session.jsonl"
        log.write_text("{}\n")
        d.chmod(0o555)
        try:
            delete_session_log(log)  # should not raise
        finally:
            d.chmod(0o755)


# =========================================================================
# 5. SESSION ORCHESTRATOR EDGE CASES
# =========================================================================


class TestSessionEdgeCases:
    def test_nonexistent_workspace(self):
        session = ForgetSession(str(SCRATCH_ROOT / "nonexistent"))
        session.start()
        session.stop()

    def test_nested_sessions_lifo_restores_outer_guard(self):
        """Nested ForgetSessions share one dispatcher, so an inner stop() leaves
        the outer guard active."""
        ws1 = SCRATCH_ROOT / "ws1"
        ws2 = SCRATCH_ROOT / "ws2"
        for ws in (ws1, ws2):
            ws.mkdir(parents=True, exist_ok=True)
            (ws / "memory").mkdir()

        target = ws1 / "memory" / "outer.md"
        with ForgetSession(str(ws1)):
            with ForgetSession(str(ws2)):
                pass
            # After inner stops, outer must still block.
            with open(target, "w") as f:
                f.write("after inner closed")

        assert not target.exists(), "outer guard must survive inner stop (LIFO)"

    def test_overlapping_sessions_lifo_stop_keeps_guard(self):
        """Two sessions on the same workspace stopped in LIFO order keep the
        first guard active until its own stop()."""
        s1 = ForgetSession(str(SCRATCH_ROOT))
        s2 = ForgetSession(str(SCRATCH_ROOT))
        s1.start()
        s2.start()
        s2.stop()

        target = SCRATCH_ROOT / "memory" / "concurrent.md"
        with open(target, "w") as f:
            f.write("after s2 stopped")
        s1.stop()

        assert not target.exists(), "s1 guard must survive s2 stop (LIFO)"

    def test_overlapping_sessions_out_of_order_stop_keeps_guard(self):
        """Stopping the OUTER session first must leave the inner one blocking,
        and the last stop must hand back a working open()."""
        import builtins
        real_open = builtins.open
        s1 = ForgetSession(str(SCRATCH_ROOT))
        s2 = ForgetSession(str(SCRATCH_ROOT))
        target = SCRATCH_ROOT / "memory" / "out_of_order.md"
        s1.start()
        s2.start()
        s1.stop()
        try:
            with open(target, "w") as f:
                f.write("after s1 stopped")
        finally:
            s2.stop()
            restored = builtins.open is real_open
            builtins.open = real_open  # never leave a stale guard behind for other tests
        assert not target.exists()
        assert restored

    def test_guard_restored_after_stop(self):
        """Open and pathlib methods must all be restored after stop."""
        import builtins
        original = builtins.open
        original_io_open = io.open
        original_path_open = Path.open
        original_write_text = Path.write_text
        original_write_bytes = Path.write_bytes
        guard = ForgetGuard(str(SCRATCH_ROOT))
        guard.start()
        guard.stop()
        assert builtins.open is original
        assert io.open is original_io_open
        assert Path.open is original_path_open
        assert Path.write_text is original_write_text
        assert Path.write_bytes is original_write_bytes

    def test_pathlib_methods_restored_after_exception(self):
        original_write_text = Path.write_text
        original_write_bytes = Path.write_bytes
        with pytest.raises(RuntimeError, match="test exception"), ForgetGuard(str(SCRATCH_ROOT)):
            raise RuntimeError("test exception")
        assert Path.write_text is original_write_text
        assert Path.write_bytes is original_write_bytes
