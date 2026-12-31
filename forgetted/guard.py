"""
forgetted.guard — Write-blocking interceptor for forgetted mode.

Patches ``builtins.open``, ``io.open`` and ``pathlib.Path.open`` while active so
writes to protected workspace paths silently vanish. ``Path.write_text`` and
``Path.write_bytes`` go through ``Path.open`` and are covered with it. Read-only
access is never blocked. Only the path passed to these functions is checked, not what
a custom ``opener`` opens. ``os.open``, ``io.FileIO`` and other routes that do not use
these functions remain outside this guard's coverage; README.md lists them.

``os.replace``, ``os.rename``, ``Path.replace`` and ``Path.rename`` are patched for one
case only: they refuse to move a file whose write was dropped. The file still has its
old content, and moving it into place would replace good data with that.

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
    - Returns no-op StringIO/BytesIO for a blocked open(). Code that needs a real
      file afterwards (fileno, name, a move) can still raise
    - Restores the original functions when the last active guard stops
"""

import builtins
import functools
import io
import logging
import os
import re
import threading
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
_active_guards = []
_originals = []

# Held while a guard starts or stops. Never log while holding it: a log handler may
# open a file, and another thread may hold that handler's lock.
_lock = threading.RLock()


class DroppedWriteError(RuntimeError):
    """Raised when code moves a file whose write was dropped in this session.

    Not an ``OSError``, because ``shutil.move`` answers that by copying the old
    content to the destination.
    """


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
        # Iterate over a copy: another thread may stop a guard meanwhile.
        blocking = [guard for guard in reversed(tuple(_active_guards)) if guard._blocks(file, mode)]
        if blocking:
            blocking[0]._blocked_count += 1
            for guard in blocking:
                guard._remember_dropped(file)
            return io.BytesIO() if "b" in mode else io.StringIO()
        return original(file, mode, *args, **kwargs)

    return guarded_open


def _guarded_move(original):
    """Wrap a rename-style callable so that it refuses a file whose write was dropped."""

    @functools.wraps(original)
    def guarded_move(src, *args, **kwargs):
        if any(guard._was_dropped(src, kwargs.get("src_dir_fd")) for guard in tuple(_active_guards)):
            raise DroppedWriteError(
                f"cannot move {os.fspath(src)!r}: a write to it was dropped in this forgetted session, "
                "so it does not hold the new content. No file was changed."
            )
        return original(src, *args, **kwargs)

    return guarded_move


# Path.open is patched as well as io.open because Python 3.10's pathlib keeps its
# own reference to io.open. Path.rename and Path.replace are patched for the same
# reason on Python 3.9.
_ENTRY_POINTS = (
    (builtins, "open", _guarded),
    (io, "open", _guarded),
    (Path, "open", _guarded),
    (os, "rename", _guarded_move),
    (os, "replace", _guarded_move),
    (Path, "rename", _guarded_move),
    (Path, "replace", _guarded_move),
)


def _names(path) -> set[str]:
    """Return the real path of *path* and, if it is a link, the path of the link itself."""
    path = os.fsdecode(path)
    parent, name = os.path.split(path)
    return {os.path.realpath(path), os.path.join(os.path.realpath(parent), name)}


def forget_dropped_write(path) -> None:
    """Let *path* be moved again. Used by the log cleanup, which moves the old log on purpose."""
    for guard in tuple(_active_guards):
        for name in _names(path):
            guard._dropped.pop(name, None)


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
        self._entries = 0  # how many ``with`` blocks are using this object
        self._entry_lock = threading.RLock()
        self._dropped = {}  # path -> (device, inode) of files and links whose write was dropped

    # -- public API ---------------------------------------------------------

    def start(self):
        """Activate write blocking for open(), io.open() and pathlib writes."""
        with _lock:
            if self.active:
                return
            self._blocked_count = 0
            self._dropped = {}
            if not _active_guards:
                for owner, name, wrap in _ENTRY_POINTS:
                    original = getattr(owner, name)
                    _originals.append((owner, name, original))
                    setattr(owner, name, wrap(original))
            _active_guards.append(self)
            self.active = True
        logger.info("🫥 Forgetted guard active — writes to protected paths are blocked")

    def stop(self):
        """Deactivate write blocking; the last active guard restores the originals."""
        with _lock:
            if not self.active:
                return
            self.active = False  # first, so it is never True while writes get through
            _active_guards.remove(self)
            if not _active_guards:
                while _originals:
                    setattr(*_originals.pop())
        logger.info("🫥 Forgetted guard stopped — %d write(s) blocked", self._blocked_count)

    @property
    def blocked_count(self) -> int:
        """Number of write attempts blocked since guard was started."""
        return self._blocked_count

    # -- context manager ----------------------------------------------------

    def __enter__(self):
        with self._entry_lock:
            self.start()
            self._entries += 1
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        # The same guard may be entered more than once; only the last exit stops it.
        with self._entry_lock:
            self._entries -= 1
            if self._entries == 0:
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
        """Return True if opening *file* in *mode* must be blocked."""
        # An integer is an already open file descriptor, not a path.
        if isinstance(file, int) or not self._is_write_mode(mode):
            return False
        filepath = Path(os.fsdecode(file))
        if not self._is_protected(filepath):
            return False
        logger.debug("🫥 Blocked write to %s (mode=%s)", filepath, mode)
        return True

    def _remember_dropped(self, file) -> None:
        """Note an existing file whose write was dropped: its content is now out of date.

        A link is noted as well as its target, because the target may not exist.
        """
        for path in _names(file):
            try:
                found = os.lstat(path)
            except OSError:
                continue  # No file, so there is nothing old to move.
            self._dropped[path] = (found.st_dev, found.st_ino)

    def _was_dropped(self, src, dir_fd) -> bool:
        """Return True if *src* is still the old file, or a link, of a dropped write."""
        if not self._dropped:
            return False
        identities = set()
        for follow in (False, True):
            try:
                found = os.stat(src, dir_fd=dir_fd, follow_symlinks=follow)
            except (OSError, TypeError, ValueError):
                break  # No such file, or a link to nothing.
            identities.add((found.st_dev, found.st_ino))
        for path, dropped in self._dropped.copy().items():
            if dropped not in identities:
                continue
            # A deleted file's inode can be reused, so check the path as well.
            try:
                current = os.lstat(path)
            except OSError:
                continue
            if (current.st_dev, current.st_ino) == dropped:
                return True
        return False
