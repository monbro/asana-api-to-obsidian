"""
Prevent two export runs on the same vault at the same time.
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path

from src.utils.files import safe_delete

logger = logging.getLogger(__name__)

LOCK_FILENAME = ".asana_export.lock"


class LockedError(RuntimeError):
    """Another run holds the lock."""


class RunLock:
    """Lock file holding PID and start time; use as a context manager."""

    def __init__(self, vault_path: Path) -> None:
        self._path = vault_path / LOCK_FILENAME

    def __enter__(self) -> "RunLock":
        try:
            self._create()
        except FileExistsError:
            pid = self._owner()
            if pid and self._is_alive(pid):
                raise LockedError(f"Another export (PID {pid}) holds {self._path}")
            logger.warning("Taking over stale lock %s (PID %s).", self._path, pid)
            safe_delete(self._path, dry_run=False, expendable=True)
            self._create()
        return self

    def __exit__(self, *exc_info) -> None:
        safe_delete(self._path, dry_run=False, expendable=True)

    def _create(self) -> None:
        with open(self._path, "x", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "started": datetime.now().isoformat()}, f)

    def _owner(self) -> int:
        try:
            return int(json.loads(self._path.read_text(encoding="utf-8"))["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0

    @staticmethod
    def _is_alive(pid: int) -> bool:
        if os.name == "nt":  # os.kill() would terminate the process there
            return True
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True
