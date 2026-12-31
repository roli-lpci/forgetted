"""
forgetted.guard — Write-blocking interceptor for forgetted mode.

Patches ``builtins.open``, ``io.open`` and ``pathlib.Path.open`` while active so
writes to protected workspace paths silently vanish. ``Path.write_text`` and
``Path.write_bytes`` go through ``Path.open`` and are covered with it. Reads are
never blocked. Only the path passed to these functions is checked, not what a custom
``opener`` opens. ``os.open``, ``io.FileIO`` and other routes that do not use these
functions remain outside this guard's coverage; README.md lists them.

This is the core primitive: "this session can read from memory but cannot
write to it." A fork without consequence — the branch exists in context
but is never merged back into the agent's persistent state.

Protected paths:
    - memory/ directory (daily logs, checkpoints)
    - DELIVERABLES.md
    - Any *.jsonl file (session logs)

Security model:
    - Input: workspace path (trusted, set by caller)
    - Patches common Python file-write entry points at process level
    - Returns no-op StringIO/BytesIO instead of raising — agent code doesn't crash
    - Restores the original functions when the last active guard stops
"""

import builtins
import functools
import io
import logging
import os
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Modes that involve writing — we block these on protected paths.
_WRITE_MODES = re.compile(r"[wax+]", re.IGNORECASE)

# Default protected path patterns (relative to workspace root).
_DEFAULT_PROTECTED = {
    "memory",           # entire memory/ directory tree
    "DELIVERABLES.md",  # shared deliverables log
}

# File extensions that are always blocked inside the workspace.
_BLOCKED_EXTENSIONS = {".jsonl"}

# All active guards share one dispatcher per entry point. It is installed when the
# first guard starts and removed when the last one stops, so overlapping guards
# may stop in any order.
#
# Path.open is patched as well as io.open because Python 3.10's pathlib keeps its
# own reference to io.open.
_ENTRY_POINTS = ((builtins, "open"), (io, "open"), (Path, "open"))
_active_guards = []
_originals = []


def _opens_inside_directory(file, args, kwargs) -> bool:
    """Return True for a directory opened with a custom ``opener``.

    ``tempfile`` does this on Python 3.10+: it passes the directory and lets the
    opener create the file. Answering with a no-op handle would leave it without
    a file name and make it raise on close.
    """
    opener = kwargs.get("opener") or (args[5] if len(args) > 5 else None)
    return opener is not None and not isinstance(file, int) and os.path.isdir(file)


def _guarded(original):
    """Wrap an ``open``-style callable so that protected writes vanish."""

    @functools.wraps(original)
    def guarded_open(file, mode="r", *args, **kwargs):
        if _opens_inside_directory(file, args, kwargs):
            return original(file, mode, *args, **kwargs)
        for guard in reversed(_active_guards):
            if guard._blocks(file, mode):
                return io.BytesIO() if "b" in mode else io.StringIO()
        return original(file, mode, *args, **kwargs)

    return guarded_open


class ForgetGuard:
    """Context manager that blocks file writes to protected workspace paths.

    Parameters
    ----------
    workspace_path : str
        Absolute path to the agent workspace root.
    extra_protected : set[str], optional
        Additional relative paths or directory names to protect.

    Usage
    -----
    ::

        guard = ForgetGuard("/path/to/workspace")
        guard.start()
        # ... agent runs, writes to memory/ silently vanish ...
        guard.stop()

    Or as a context manager::

        with ForgetGuard("/path/to/workspace"):
            ...
    """

    def __init__(self, workspace_path: str, extra_protected: Optional[set[str]] = None):
        self.workspace = Path(workspace_path).resolve()
        self.protected = _DEFAULT_PROTECTED | (extra_protected or set())
        self.active = False
        self._blocked_count = 0

    # -- public API ---------------------------------------------------------

    def start(self):
        """Activate write blocking for open(), io.open() and pathlib writes."""
        if self.active:
            return
        self._blocked_count = 0
        if not _active_guards:
            for owner, name in _ENTRY_POINTS:
                original = getattr(owner, name)
                _originals.append((owner, name, original))
                setattr(owner, name, _guarded(original))
        _active_guards.append(self)
        self.active = True
        logger.info("🫥 Forgetted guard active — writes to protected paths are blocked")

    def stop(self):
        """Deactivate write blocking; the last active guard restores the originals."""
        if not self.active:
            return
        _active_guards.remove(self)
        if not _active_guards:
            while _originals:
                setattr(*_originals.pop())
        self.active = False
        logger.info("🫥 Forgetted guard stopped — %d write(s) blocked", self._blocked_count)

    @property
    def blocked_count(self) -> int:
        """Number of write attempts blocked since guard was started."""
        return self._blocked_count

    # -- context manager ----------------------------------------------------

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.stop()
        return False

    # -- internal -----------------------------------------------------------

    def _is_protected(self, filepath: Path) -> bool:
        """Check if *filepath* falls under a protected path."""
        try:
            resolved = filepath.resolve()
        except (OSError, ValueError):
            return False

        # Must be inside the workspace to be subject to protection.
        try:
            rel = resolved.relative_to(self.workspace)
        except ValueError:
            return False

        # Check extension blocklist (e.g., .jsonl anywhere in workspace).
        if resolved.suffix in _BLOCKED_EXTENSIONS:
            return True

        # Check protected directories and files.
        rel_parts = rel.parts
        for protected in self.protected:
            # Direct filename match (e.g., "DELIVERABLES.md").
            if rel_parts and rel_parts[-1] == protected:
                return True
            # Directory match (e.g., "memory" matches memory/anything).
            if protected in rel_parts:
                return True

        return False

    def _is_write_mode(self, mode: str) -> bool:
        """Return True if *mode* involves writing."""
        return bool(_WRITE_MODES.search(mode))

    def _blocks(self, file, mode) -> bool:
        """Return True, and count it, if opening *file* in *mode* must be blocked."""
        # An integer is an already open file descriptor, not a path.
        if isinstance(file, int) or not self._is_write_mode(mode):
            return False
        filepath = Path(os.fsdecode(file))
        if not self._is_protected(filepath):
            return False
        self._blocked_count += 1
        logger.debug("🫥 Blocked write to %s (mode=%s)", filepath, mode)
        return True
