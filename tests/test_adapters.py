"""Tests for persistence adapters."""

import asyncio
import contextvars
import shutil
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from forgetted import guard as guard_module
from forgetted.adapters import native
from forgetted.adapters.file_write import FileWriteAdapter
from forgetted.adapters.native import CrewAIAdapter, HindsightAdapter
from forgetted.session import ForgetSession

SCRATCH_ROOT = Path("/tmp/incognito-test/scratch")


@pytest.fixture(autouse=True)
def clean_scratch():
    if SCRATCH_ROOT.exists():
        shutil.rmtree(SCRATCH_ROOT)
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    (SCRATCH_ROOT / "memory").mkdir()
    yield
    for guard in tuple(guard_module._active_guards):
        guard.stop()  # a failed test must not leave a session behind


class TestFileWriteAdapter:
    def test_implements_interface(self):
        adapter = FileWriteAdapter(str(SCRATCH_ROOT))
        assert adapter.name == "file-write"
        assert not adapter.is_active

    def test_disable_enables_guard(self):
        adapter = FileWriteAdapter(str(SCRATCH_ROOT))
        adapter.disable()
        assert adapter.is_active
        adapter.enable()
        assert not adapter.is_active

    def test_blocks_writes_when_disabled(self):
        target = SCRATCH_ROOT / "memory" / "blocked.md"
        adapter = FileWriteAdapter(str(SCRATCH_ROOT))

        adapter.disable()
        with open(target, "w") as f:
            f.write("should vanish")
        adapter.enable()

        assert not target.exists()

    def test_blocked_count(self):
        adapter = FileWriteAdapter(str(SCRATCH_ROOT))
        adapter.disable()

        with open(SCRATCH_ROOT / "memory" / "a.md", "w") as f:
            f.write("1")
        with open(SCRATCH_ROOT / "memory" / "b.md", "w") as f:
            f.write("2")

        adapter.enable()
        assert adapter.blocked_count == 2

    def test_cleanup_is_noop(self):
        adapter = FileWriteAdapter(str(SCRATCH_ROOT))
        adapter.cleanup()  # should not raise

    def test_idempotent_disable(self):
        adapter = FileWriteAdapter(str(SCRATCH_ROOT))
        adapter.disable()
        adapter.disable()  # no error
        adapter.enable()

    def test_idempotent_enable(self):
        adapter = FileWriteAdapter(str(SCRATCH_ROOT))
        adapter.disable()
        adapter.enable()
        adapter.enable()  # no error


class TestMem0Adapter:
    """Test mem0 adapter with mocked Memory instance."""

    def _make_mock_memory(self):
        mock = MagicMock()
        mock.add = MagicMock(return_value={"results": [{"id": "test"}]})
        mock.update = MagicMock(return_value={"results": []})
        mock.get_all = MagicMock(return_value=[])
        mock.delete = MagicMock()
        return mock

    def test_import_and_interface(self):
        from forgetted.adapters.mem0 import Mem0Adapter

        mock_memory = self._make_mock_memory()
        adapter = Mem0Adapter(mock_memory)
        assert adapter.name == "mem0"
        assert not adapter.is_active

    def test_disable_blocks_add(self):
        from forgetted.adapters.mem0 import Mem0Adapter

        mock_memory = self._make_mock_memory()
        original_add = mock_memory.add
        adapter = Mem0Adapter(mock_memory)

        adapter.disable()
        assert adapter.is_active

        # Call add — should be the no-op, not the original
        result = mock_memory.add("secret data")
        assert result.get("blocked_by") == "forgetted"
        original_add.assert_not_called()

        adapter.enable()
        assert not adapter.is_active

    def test_enable_restores_original_methods(self):
        from forgetted.adapters.mem0 import Mem0Adapter

        mock_memory = self._make_mock_memory()
        original_add = mock_memory.add
        adapter = Mem0Adapter(mock_memory)

        adapter.disable()
        adapter.enable()

        # Should be the original method again
        assert mock_memory.add is original_add

    def test_cleanup_with_no_memories(self):
        from forgetted.adapters.mem0 import Mem0Adapter

        mock_memory = self._make_mock_memory()
        adapter = Mem0Adapter(mock_memory)

        adapter.disable()
        adapter.enable()
        adapter.cleanup()  # should not raise

    def test_cleanup_deletes_new_timezone_aware_iso_memories_only(self):
        from forgetted.adapters.mem0 import Mem0Adapter

        boundary = datetime(2026, 7, 31, 12, 0, tzinfo=timezone.utc)
        mock_memory = self._make_mock_memory()
        mock_memory.get_all.return_value = {
            "results": [
                {"id": "old", "created_at": (boundary - timedelta(seconds=1)).isoformat()},
                {"id": "new-offset", "created_at": (boundary + timedelta(seconds=1)).isoformat()},
                {"id": "new-z", "created_at": "2026-07-31T12:00:02Z"},
                {"id": "ambiguous", "created_at": "2026-07-31T12:00:03"},
                {"id": "invalid", "created_at": "not-a-timestamp"},
            ]
        }
        adapter = Mem0Adapter(mock_memory)
        adapter._window_start = boundary.timestamp()

        adapter.cleanup()

        assert [call.args[0] for call in mock_memory.delete.call_args_list] == ["new-offset", "new-z"]

    def test_cleanup_keeps_memories_added_after_writes_are_restored(self):
        """Another thread may add a memory normally while cleanup is running."""
        from forgetted.adapters.mem0 import Mem0Adapter

        class Store:
            def __init__(self):
                self.rows = {}

            def add(self, text):
                self.rows[text] = datetime.now(timezone(timedelta(hours=-8))).isoformat()

            def get_all(self, user_id):
                if not session.is_active:
                    thread = threading.Thread(target=self.add, args=("normal",))
                    thread.start()
                    thread.join()
                return {"results": [{"id": text, "created_at": at} for text, at in self.rows.items()]}

            def delete(self, memory_id):
                del self.rows[memory_id]

        store = Store()
        store.add("before")
        time.sleep(0.01)
        session = ForgetSession(str(SCRATCH_ROOT), adapters=[Mem0Adapter(store)])
        with session:
            store.add("blocked")
            time.sleep(0.01)
            Store.add(store, "leaked")
            time.sleep(0.01)
        assert sorted(store.rows) == ["before", "normal"]

    @pytest.mark.parametrize(
        ("created_at", "deleted"),
        [
            ("2026-07-31T12:00:05.250000+00:00", True),
            ("2026-07-31T05:00:05.250000-07:00", True),
            ("2026-07-31T12:00:09.600000+00:00", False),  # after the end
            ("2026-07-31T05:00:09.600000-07:00", False),
            ("2026-07-31T12:00:08+00:00", True),
            ("2026-07-31T12:00:09+00:00", False),  # cut to seconds: may be from after the end
            ("2026-07-31T12:00:09.500000+00:00", False),  # exactly the end
            ("2026-07-31T12:00:05.250000", False),  # no time zone
            ("", False),
            (None, False),
        ],
    )
    def test_cleanup_deletes_only_what_was_certainly_created_in_the_window(self, created_at, deleted):
        from forgetted.adapters.mem0 import Mem0Adapter

        start = datetime(2026, 7, 31, 12, 0, 1, tzinfo=timezone.utc).timestamp()
        mock_memory = self._make_mock_memory()
        mock_memory.get_all.return_value = {"results": [{"id": "x", "created_at": created_at}]}
        adapter = Mem0Adapter(mock_memory)
        adapter._window_start, adapter._window_end = start, start + 8.5

        adapter.cleanup()

        assert mock_memory.delete.called is deleted

    def test_cleanup_keeps_support_for_epoch_timestamps(self):
        from forgetted.adapters.mem0 import Mem0Adapter

        mock_memory = self._make_mock_memory()
        mock_memory.get_all.return_value = [
            {"id": "old", "created_at": 99.0},
            {"id": "new", "created_at": 101.0},
        ]
        adapter = Mem0Adapter(mock_memory)
        adapter._window_start = 100.0

        adapter.cleanup()

        mock_memory.delete.assert_called_once_with("new")

    def test_idempotent_disable(self):
        from forgetted.adapters.mem0 import Mem0Adapter

        mock_memory = self._make_mock_memory()
        adapter = Mem0Adapter(mock_memory)

        adapter.disable()
        adapter.disable()  # no error, should not double-patch
        adapter.enable()

    def test_idempotent_enable(self):
        from forgetted.adapters.mem0 import Mem0Adapter

        mock_memory = self._make_mock_memory()
        adapter = Mem0Adapter(mock_memory)

        adapter.disable()
        adapter.enable()
        adapter.enable()  # no error


@pytest.fixture(params=[(CrewAIAdapter, "read_only", "crewai")])
def native_adapter(request):
    adapter_type, flag, name = request.param
    target = SimpleNamespace(**{flag: False})
    adapter = adapter_type(target)
    yield adapter, target, flag, name
    native._leases.pop(adapter._lease_key, None)


def test_native_adapter_disables_and_restores(native_adapter):
    adapter, target, flag, name = native_adapter
    assert adapter.name == name
    assert not adapter.is_active

    adapter.disable()
    adapter.disable()
    assert getattr(target, flag) is True
    assert adapter.is_active

    adapter.enable()
    adapter.enable()
    assert getattr(target, flag) is False
    assert not adapter.is_active


def test_native_adapter_preserves_preexisting_true(native_adapter):
    adapter, target, flag, _ = native_adapter
    setattr(target, flag, True)

    adapter.disable()
    adapter.enable()

    assert getattr(target, flag) is True


def test_native_adapters_restore_after_last_owner_exits(native_adapter):
    first, target, flag, _ = native_adapter
    second = type(first)(target)

    first.disable()
    second.disable()
    first.enable()
    assert getattr(target, flag) is True

    second.enable()
    assert getattr(target, flag) is False


def test_native_adapter_rejects_unsupported_version(native_adapter):
    adapter, _, flag, _ = native_adapter
    with pytest.raises(AttributeError, match=flag):
        type(adapter)(SimpleNamespace())


class _FakeHindsight:
    """Suspends the way the released client does: with a ContextVar and its token."""

    def __init__(self):
        self.suspension_depth = 0
        self._suspended = contextvars.ContextVar("suspended", default=False)

    @property
    def suspended(self):
        return self._suspended.get()

    @contextmanager
    def suspend_retains(self):
        token = self._suspended.set(True)
        self.suspension_depth += 1
        try:
            yield
        finally:
            self.suspension_depth -= 1
            self._suspended.reset(token)


def test_hindsight_adapter_enters_and_exits_suspend_retains_idempotently():
    target = _FakeHindsight()
    adapter = HindsightAdapter(target)

    adapter.disable()
    adapter.disable()
    assert adapter.is_active
    assert target.suspension_depth == 1

    adapter.enable()
    adapter.enable()
    assert not adapter.is_active
    assert target.suspension_depth == 0


def test_hindsight_adapters_support_nested_scopes_on_one_client():
    target = _FakeHindsight()
    outer = HindsightAdapter(target)
    inner = HindsightAdapter(target)

    outer.disable()
    inner.disable()
    assert target.suspension_depth == 1  # shared, entered once

    inner.enable()
    assert target.suspended
    outer.enable()
    assert not target.suspended
    assert target.suspension_depth == 0
    assert native._suspensions == []


def test_overlapping_hindsight_sessions_may_stop_outer_first():
    target = _FakeHindsight()
    first = ForgetSession(str(SCRATCH_ROOT), adapters=[HindsightAdapter(target)])
    second = ForgetSession(str(SCRATCH_ROOT), adapters=[HindsightAdapter(target)])

    first.start()
    second.start()
    first.stop()
    assert target.suspended, "the second session is still active"
    second.stop()
    assert not target.suspended, "no session is left"


def test_hindsight_suspension_is_not_shared_between_tasks():
    """Each task has its own suspension, so each must enter and exit its own."""
    target = _FakeHindsight()

    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()

        async def other_task():
            adapter = HindsightAdapter(target)
            adapter.disable()
            started.set()
            await release.wait()
            assert target.suspended
            adapter.enable()
            assert not target.suspended

        task = asyncio.create_task(other_task())
        await started.wait()
        assert not target.suspended
        adapter = HindsightAdapter(target)
        adapter.disable()
        assert target.suspended
        release.set()
        await task
        assert target.suspended
        adapter.enable()
        assert not target.suspended

    asyncio.run(scenario())
    assert native._suspensions == []


def test_hindsight_adapter_exits_scope_after_exception_and_can_restart():
    target = _FakeHindsight()
    adapter = HindsightAdapter(target)

    with pytest.raises(RuntimeError, match="stop"), ForgetSession(
        str(SCRATCH_ROOT), adapters=[adapter]
    ):
        assert target.suspension_depth == 1
        raise RuntimeError("stop")
    assert not adapter.is_active
    assert target.suspension_depth == 0

    adapter.disable()
    assert target.suspension_depth == 1
    adapter.enable()
    assert target.suspension_depth == 0


def test_hindsight_adapter_requires_context_manager_api():
    with pytest.raises(AttributeError, match="suspend_retains"):
        HindsightAdapter(SimpleNamespace(retain_suspended=False))


def test_hindsight_adapter_with_released_client_needs_no_server():
    hindsight_client = pytest.importorskip("hindsight_client")
    client = hindsight_client.Hindsight(base_url="http://127.0.0.1:1")
    adapter = HindsightAdapter(client)

    adapter.disable()
    assert adapter.is_active
    adapter.enable()
    assert not adapter.is_active


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_overlapping_sessions_with_released_hindsight_client(order):
    """Only the final network call is replaced; nothing is sent."""
    hindsight_client = pytest.importorskip("hindsight_client")

    async def scenario():
        client = hindsight_client.Hindsight(base_url="http://127.0.0.1:1")
        sent = []

        async def transport(*args, **kwargs):
            sent.append(args)

        client.memory.retain_memories = transport

        async def retain():
            sent.clear()
            await client.aretain("bank", "text")
            return bool(sent)

        sessions = [ForgetSession(str(SCRATCH_ROOT), adapters=[HindsightAdapter(client)]) for _ in range(2)]
        seen = [await retain()]
        for session in sessions:
            session.start()
        seen.append(await retain())
        for index in order:
            sessions[index].stop()
            seen.append(await retain())
        await client.aclose()
        return seen

    assert asyncio.run(scenario()) == [True, False, False, True]


def test_native_adapter_cleanup_is_noop(native_adapter):
    adapter, target, flag, _ = native_adapter
    adapter.disable()
    adapter.enable()
    adapter.cleanup()
    assert getattr(target, flag) is False


class _BarrierLock:
    """Instrumented stand-in for ``native._leases_lock``.

    The first ``parties`` acquirers are parked at a barrier *before* the real
    lock is taken, so every caller is guaranteed to have entered ``disable`` or
    ``enable`` before any of them commits a state change. That makes a check or
    assignment placed outside the critical section race deterministically,
    without sleeps.
    """

    def __init__(self, parties: int):
        self._lock = threading.RLock()
        self._barrier = threading.Barrier(parties)
        self._gate = threading.Lock()
        self._remaining = parties

    def acquire(self, blocking: bool = True, timeout: float = -1):
        with self._gate:
            park = self._remaining > 0
            if park:
                self._remaining -= 1
        if park:
            self._barrier.wait(timeout=5)
        return self._lock.acquire(blocking, timeout)

    def release(self) -> None:
        self._lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc_info) -> None:
        self.release()


def _run_concurrently(call, parties):
    """Run ``call`` on ``parties`` threads; return whatever each one raised."""
    errors = []

    def worker():
        try:
            call()
        except Exception as exc:  # the unsynchronized race surfaces as KeyError
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(parties)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in threads), "concurrent lifecycle call deadlocked"
    return errors


def test_native_adapter_concurrent_disable_takes_a_single_lease(native_adapter, monkeypatch):
    adapter, target, flag, _ = native_adapter
    monkeypatch.setattr(native, "_leases_lock", _BarrierLock(2))

    errors = _run_concurrently(adapter.disable, 2)

    assert errors == []
    assert adapter.is_active
    assert getattr(target, flag) is True
    assert native._leases[adapter._lease_key][2] == 1

    adapter.enable()
    assert not adapter.is_active
    assert getattr(target, flag) is False
    assert adapter._lease_key not in native._leases


def test_native_adapter_concurrent_enable_releases_a_single_lease(native_adapter, monkeypatch):
    adapter, target, flag, _ = native_adapter
    adapter.disable()
    monkeypatch.setattr(native, "_leases_lock", _BarrierLock(2))

    errors = _run_concurrently(adapter.enable, 2)

    assert errors == []
    assert not adapter.is_active
    assert getattr(target, flag) is False
    assert adapter._lease_key not in native._leases
