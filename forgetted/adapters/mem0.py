"""
forgetted.adapters.mem0 — mem0 semantic memory adapter.

Disables mem0 writes during a forgetted window by monkey-patching the
Memory instance's ``add`` and ``update`` methods. On cleanup, deletes
any memories added during the window (by timestamp comparison).

Requires: ``pip install mem0ai`` (optional dependency).
"""

import inspect
import logging
import time
from datetime import datetime
from typing import Any, Optional

from .base import PersistenceAdapter

logger = logging.getLogger(__name__)

# mem0 lists 20 (2.x) or 100 (1.x) memories unless told otherwise, in no
# particular order, so leaked ones can fall outside the default listing.
_CLEANUP_LIMIT = 1000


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
        self._memory.add = self._original_add
        if self._original_update is not None:
            self._memory.update = self._original_update
        self._original_add = None
        self._original_update = None
        self._active = False
        logger.info("🫥 mem0 adapter enabled — normal writes restored")

    def cleanup(self) -> None:
        """Delete any memories that leaked through during the window.

        Queries mem0 for memories created after ``_window_start`` and
        deletes them. This catches writes made by framework code that
        bypassed the patched methods.
        """
        if self._window_start == 0:
            return

        try:
            # mem0's get_all returns memories with metadata including created_at
            all_memories = self._list_memories()
            if not all_memories:
                return

            # Handle both dict and list response formats
            memories = all_memories if isinstance(all_memories, list) else all_memories.get("results", [])
            if len(memories) >= _CLEANUP_LIMIT or (isinstance(all_memories, dict) and all_memories.get("next")):
                logger.warning("🫥 mem0 cleanup saw only part of the stored memories; leaked ones may remain")
            deleted = 0
            for mem in memories:
                created = _created_at_epoch(mem.get("created_at"))
                if created is not None and created >= self._window_start:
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

    def _list_memories(self) -> Any:
        """Call ``get_all`` in the form the installed mem0 version accepts.

        mem0 2.x takes the user ID inside ``filters`` and rejects a top-level
        ``user_id``; 1.x takes ``user_id`` directly.
        """
        get_all = self._memory.get_all
        try:
            params = inspect.signature(get_all).parameters
        except (TypeError, ValueError):
            params = {}

        limits = {name: _CLEANUP_LIMIT for name in ("top_k", "limit") if name in params}
        # ``options`` marks the 2.x hosted client, which takes filters as a keyword.
        if "user_id" not in params and ("filters" in params or "options" in params):
            return get_all(filters={"user_id": self._user_id}, **limits)
        return get_all(user_id=self._user_id, **limits)
