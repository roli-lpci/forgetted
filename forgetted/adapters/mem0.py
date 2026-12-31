"""
forgetted.adapters.mem0 — mem0 semantic memory adapter.

Disables mem0 writes during a forgetted window by monkey-patching the
Memory instance's ``add`` and ``update`` methods. On cleanup, deletes
the memories created between the start and the end of the window (by
timestamp comparison). A memory whose time is missing or unclear is kept.

Requires: ``pip install mem0ai`` (optional dependency).
"""

import logging
import time
from datetime import datetime
from typing import Any, Optional

from .base import PersistenceAdapter

logger = logging.getLogger(__name__)


def _created_at_epoch(value: Any) -> Optional[float]:
    """Return an epoch for unambiguous mem0 timestamps, else ``None``."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, str):
        return None

    normalized = value.strip()
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.timestamp()


def _created_between(created: Optional[float], start: float, end: float) -> bool:
    """Return True only if a memory was certainly created after *start* and before *end*.

    A store may cut timestamps to milliseconds, seconds or minutes, so the real time
    can be later than *created* by up to that unit. Near the end of the window such a
    memory may be a normal one from after it.
    """
    if created is None or not start < created < end:
        return False
    microseconds = round(created * 1_000_000)
    unit = next((size for size in (60_000_000, 1_000_000, 1_000) if microseconds % size == 0), 1)
    return created + unit / 1_000_000 <= end


class Mem0Adapter(PersistenceAdapter):
    """Adapter for mem0 (semantic memory layer).

    Parameters
    ----------
    memory : object
        A mem0 ``Memory`` instance. The adapter patches its ``add``
        and ``update`` methods during the forgetted window.
    user_id : str, optional
        mem0 user ID for scoped cleanup queries.

    Example
    -------
    ::

        from mem0 import Memory
        from forgetted.adapters.mem0 import Mem0Adapter

        m = Memory()
        adapter = Mem0Adapter(m, user_id="roli")
    """

    def __init__(self, memory: Any, user_id: str = "default"):
        self._memory = memory
        self._user_id = user_id
        self._original_add = None
        self._original_update = None
        self._active = False
        self._window_start: float = 0
        self._window_end: float = 0

    @property
    def name(self) -> str:
        return "mem0"

    @property
    def is_active(self) -> bool:
        return self._active

    def disable(self) -> None:
        if self._active:
            return
        self._window_start = time.time()
        self._window_end = 0
        self._original_add = self._memory.add
        self._original_update = getattr(self._memory, "update", None)

        def _noop_add(*args, **kwargs):
            logger.debug("🫥 mem0 add blocked during forgetted window")
            return {"results": [], "blocked_by": "forgetted"}

        def _noop_update(*args, **kwargs):
            logger.debug("🫥 mem0 update blocked during forgetted window")
            return {"results": [], "blocked_by": "forgetted"}

        self._memory.add = _noop_add
        if self._original_update is not None:
            self._memory.update = _noop_update

        self._active = True
        logger.info("🫥 mem0 adapter disabled — add/update blocked")

    def enable(self) -> None:
        if not self._active:
            return
        # Before writes are restored: what is added from now on is not ours to delete.
        self._window_end = time.time()
        self._memory.add = self._original_add
        if self._original_update is not None:
            self._memory.update = self._original_update
        self._original_add = None
        self._original_update = None
        self._active = False
        logger.info("🫥 mem0 adapter enabled — normal writes restored")

    def cleanup(self) -> None:
        """Delete any memories that leaked through during the window.

        Queries mem0 for memories created between ``_window_start`` and
        ``_window_end`` and deletes them. This catches writes made by framework
        code that bypassed the patched methods. Other threads may already add
        memories again while this runs; those are kept.
        """
        if self._window_start == 0:
            return
        window_end = self._window_end or time.time()

        try:
            # mem0's get_all returns memories with metadata including created_at
            all_memories = self._memory.get_all(user_id=self._user_id)
            if not all_memories:
                return

            # Handle both dict and list response formats
            memories = all_memories if isinstance(all_memories, list) else all_memories.get("results", [])
            deleted = 0
            for mem in memories:
                created = _created_at_epoch(mem.get("created_at"))
                if _created_between(created, self._window_start, window_end):
                    try:
                        self._memory.delete(mem["id"])
                        deleted += 1
                    except Exception as exc:
                        logger.warning("🫥 Failed to delete mem0 memory %s: %s", mem.get("id"), exc)

            if deleted:
                logger.info("🫥 mem0 cleanup: deleted %d memories from forgetted window", deleted)
        except Exception as exc:
            logger.warning("🫥 mem0 cleanup failed (non-fatal): %s", exc)
        finally:
            self._window_start = 0
            self._window_end = 0
