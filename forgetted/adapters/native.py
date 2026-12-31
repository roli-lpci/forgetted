"""Adapters for frameworks with a native read-only boolean flag."""

from contextvars import ContextVar
from threading import RLock
from typing import Any

from .base import PersistenceAdapter

_leases: dict[tuple[int, str], tuple[Any, Any, int]] = {}
_leases_lock = RLock()


class _NativeFlagAdapter(PersistenceAdapter):
    """Toggle one framework-owned flag while a forgetted window is active."""

    flag: str
    adapter_name: str

    def __init__(self, target: Any):
        if not hasattr(target, self.flag):
            raise AttributeError(
                f"{type(self).__name__} requires {type(target).__name__}.{self.flag}; "
                "upgrade to a version that exposes this native read-only flag"
            )
        self._target = target
        self._lease_key = (id(target), self.flag)
        self._active = False

    @property
    def name(self) -> str:
        return self.adapter_name

    @property
    def is_active(self) -> bool:
        return self._active

    def disable(self) -> None:
        with _leases_lock:
            if self._active:
                return
            lease = _leases.get(self._lease_key)
            if lease is None:
                previous = getattr(self._target, self.flag)
                setattr(self._target, self.flag, True)
                _leases[self._lease_key] = (self._target, previous, 1)
            else:
                target, previous, owners = lease
                _leases[self._lease_key] = (target, previous, owners + 1)
            self._active = True

    def enable(self) -> None:
        with _leases_lock:
            if not self._active:
                return
            target, previous, owners = _leases[self._lease_key]
            if owners == 1:
                setattr(target, self.flag, previous)
                del _leases[self._lease_key]
            else:
                _leases[self._lease_key] = (target, previous, owners - 1)
            self._active = False

    def cleanup(self) -> None:
        """No sweep is needed because the framework refused writes."""


_context_probe: ContextVar[None] = ContextVar("forgetted_context_probe", default=None)


class _HindsightSuspension:
    """One entered ``suspend_retains()`` scope and the adapters that share it."""

    def __init__(self, target: Any):
        self.target = target
        self.owners = 1
        self._scope = target.suspend_retains()
        self._scope.__enter__()
        self._token = _context_probe.set(None)

    def entered_here(self) -> bool:
        """Return True in the thread or async task that entered the scope.

        A ContextVar token can only be reset in the context that created it.
        """
        try:
            _context_probe.reset(self._token)
        except ValueError:
            return False
        self._token = _context_probe.set(None)
        return True

    def exit(self) -> None:
        self._scope.__exit__(None, None, None)


_suspensions: list[_HindsightSuspension] = []


class HindsightAdapter(_NativeFlagAdapter):
    """Enter Hindsight's task-local retain suspension for the active window.

    ``Hindsight.suspend_retains()`` scopes must be exited in reverse order and in
    the thread or task that entered them. Adapters that overlap on one client in one
    thread or task therefore share a single scope: the first enters it and the last
    one to stop exits it, in whatever order they stop.
    """

    adapter_name = "hindsight"

    def __init__(self, target: Any):
        suspend_retains = getattr(target, "suspend_retains", None)
        if not callable(suspend_retains):
            raise AttributeError(
                f"{type(self).__name__} requires {type(target).__name__}.suspend_retains(); "
                "upgrade to hindsight-client 0.10.1 or newer"
            )
        self._target = target
        self._suspension = None
        self._active = False

    def disable(self) -> None:
        with _leases_lock:
            if self._active:
                return
            for suspension in _suspensions:
                if suspension.target is self._target and suspension.entered_here():
                    suspension.owners += 1
                    break
            else:
                suspension = _HindsightSuspension(self._target)
                _suspensions.append(suspension)
            self._suspension = suspension
            self._active = True

    def enable(self) -> None:
        with _leases_lock:
            if not self._active:
                return
            suspension = self._suspension
            self._suspension = None
            self._active = False
            suspension.owners -= 1
            if suspension.owners == 0:
                _suspensions.remove(suspension)
                suspension.exit()

    def cleanup(self) -> None:
        """No sweep is needed because Hindsight suppressed retains in-scope."""


class CrewAIAdapter(_NativeFlagAdapter):
    """Make a CrewAI Memory read-only for the forgetted window."""

    flag = "read_only"
    adapter_name = "crewai"
