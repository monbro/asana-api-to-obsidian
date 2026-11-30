"""
Export state management for incremental backups.

Tracks which tasks and attachments have already been exported so subsequent
runs skip already-processed items.  The state is persisted as JSON in the
vault root at ``STATE_FILENAME``.  Writes are atomic and keep a ``.bak`` copy.
All public methods are thread-safe.

File paths are stored relative to the vault (POSIX style).  Missing top-level
keys are added with empty defaults on load.
"""

import copy
import json
import logging
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.config import STATE_FILENAME
from src.utils.files import safe_delete

logger = logging.getLogger(__name__)

# Default schema — must match the structure of existing state files
_DEFAULT_STATE: Dict[str, Any] = {
    "exported_tasks": {},
    "downloaded_attachments": {},
    "reference_files": {},
    "conflicts": [],
    "project_folders": {},
    "workspace_id": None,
    "mode": None,
    "reference_hashes": {},
    "linked_attachments": [],
    "last_run": None,
    "last_sync": None,
}


class StateCorruptError(RuntimeError):
    """The state file and its backup are both unreadable."""


def is_emptied(vault_path: Path) -> bool:
    """Whether the vault holds no visible file, so its state means nothing.

    A damaged state is not discarded this way: it is reported as usual.

    Hidden files and folders (the state itself, ``.obsidian``) do not count,
    nor do the run's own logs, which exist before the state is read.
    """
    try:
        ExportState._read(vault_path / STATE_FILENAME)
    except (ValueError, OSError):
        return False
    for folder, subfolders, files in os.walk(vault_path):
        subfolders[:] = [d for d in subfolders if not d.startswith(".")]
        if Path(folder).relative_to(vault_path).parts[:2] == ("_Reports", "logs"):
            continue
        if any(not name.startswith(".") for name in files):
            return False
    return True


def stored_mode(vault_path: Path) -> Optional[str]:
    """Return the mode the vault was exported in, without changing anything.

    States from before the modes existed are mirrors.  A damaged state yields
    ``None``; loading it will report the damage.  So does an emptied vault.
    """
    if is_emptied(vault_path):
        return None
    for name in (STATE_FILENAME, f"{STATE_FILENAME}.bak"):
        path = vault_path / name
        if not path.is_file():
            continue
        try:
            data = ExportState._read(path)
        except (ValueError, OSError):
            continue
        return data.get("mode") or ("mirror" if data.get("exported_tasks") else None)
    return None


class ExportState:
    """Persistent state for incremental Asana exports.

    Usage::

        state = ExportState(vault_path)
        if not state.is_task_exported(task_id):
            # ... export the task ...
            state.mark_task_exported(task_id, str(file_path))
        state.save()
    """

    def __init__(self, vault_path: Path, load: bool = True) -> None:
        self._path: Path = vault_path / STATE_FILENAME
        self._backup_path: Path = vault_path / f"{STATE_FILENAME}.bak"
        self._data: Dict[str, Any] = {}
        self._lock = threading.RLock()
        self._unsaved_tasks = 0
        self._saved_at = time.monotonic()
        # False while the file on disk is damaged: do not copy it over .bak
        self._file_is_good = True
        if load:
            self.load()
        else:
            # Starting over: whatever is on disk must not replace the backup
            self._data = copy.deepcopy(_DEFAULT_STATE)
            self._file_is_good = False

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def discard_files(self) -> None:
        """Remove the state files of an emptied vault."""
        for path in (self._path, self._backup_path):
            if path.is_file():
                safe_delete(path, dry_run=False, expendable=True)

    def load(self) -> None:
        """Load state from disk.

        A missing file is a normal first run.  A damaged file falls back to the
        backup.

        Raises:
            StateCorruptError: If neither file can be read.
        """
        with self._lock:
            self._data = copy.deepcopy(_DEFAULT_STATE)
            self._file_is_good = True
            if not self._path.exists():
                return
            try:
                self._data.update(self._read(self._path))
                return
            except (ValueError, OSError) as exc:
                logger.warning("State file is damaged (%s), trying backup.", exc)

            try:
                self._data.update(self._read(self._backup_path))
            except (ValueError, OSError) as exc:
                raise StateCorruptError(
                    f"State file and backup are unreadable: {self._path}"
                ) from exc
            self._file_is_good = False
            logger.warning("Loaded state from backup %s.", self._backup_path)

    @staticmethod
    def _read(path: Path) -> Dict[str, Any]:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("state is not a JSON object")
        return data

    def save(self) -> None:
        """Persist state atomically.

        Raises:
            OSError: If the state cannot be written.
        """
        with self._lock:
            tmp = self._path.with_name(self._path.name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            if self._path.exists() and self._file_is_good:
                shutil.copy2(self._path, self._backup_path)
            os.replace(tmp, self._path)
            self._file_is_good = True
            self._unsaved_tasks = 0
            self._saved_at = time.monotonic()

    def save_if_due(self, every_n: int = 25, every_seconds: float = 60) -> bool:
        """Call after each finished task; saves every *every_n* calls or
        *every_seconds* seconds.  Returns ``True`` if it saved."""
        with self._lock:
            self._unsaved_tasks += 1
            if (
                self._unsaved_tasks < every_n
                and time.monotonic() - self._saved_at < every_seconds
            ):
                return False
            self.save()
            return True

    # ------------------------------------------------------------------
    # Tasks
    # ------------------------------------------------------------------

    def is_task_exported(self, task_id: str) -> bool:
        """Return ``True`` if *task_id* has been exported in a previous run."""
        with self._lock:
            return task_id in self._data["exported_tasks"]

    def get_task_record(self, task_id: str) -> Optional[Dict[str, Any]]:
        """Return the stored record for *task_id*, or ``None`` if not present."""
        with self._lock:
            return self._data["exported_tasks"].get(task_id)

    def get_task_path(self, task_id: str) -> Optional[str]:
        """Return the stored file path for *task_id*, or ``None``."""
        with self._lock:
            record = self.get_task_record(task_id)
            if not record:
                return None
            return record.get("file")

    def mark_task_exported(
        self,
        task_id: str,
        file_path: str,
        asana_modified_at: Optional[str] = None,
        content_hash: Optional[str] = None,
        project_gid: Optional[str] = None,
    ) -> None:
        """Record that *task_id* was exported to *file_path*."""
        with self._lock:
            record: Dict[str, Any] = {
                "file": file_path,
                "exported_at": datetime.now().isoformat(),
            }
            if asana_modified_at:
                record["asana_modified_at"] = asana_modified_at
            if content_hash:
                record["content_hash"] = content_hash
            if project_gid:
                record["project_gid"] = project_gid
            # Rewriting an archived file does not bring it back
            previous = self._data["exported_tasks"].get(task_id) or {}
            if previous.get("archived"):
                record["archived"] = previous["archived"]
            self._data["exported_tasks"][task_id] = record

    def set_task_path(self, task_id: str, file_path: str) -> None:
        """Update the path of an exported task (the file was moved)."""
        with self._lock:
            self._data["exported_tasks"].setdefault(task_id, {})["file"] = file_path

    def task_ids(self) -> List[str]:
        """Return the GIDs of all exported tasks."""
        with self._lock:
            return list(self._data["exported_tasks"])

    def update_task(self, task_id: str, **fields: Any) -> None:
        """Change fields of an existing record; ``None`` removes a field."""
        with self._lock:
            record = self._data["exported_tasks"].setdefault(task_id, {})
            for key, value in fields.items():
                if value is None:
                    record.pop(key, None)
                else:
                    record[key] = value

    # ------------------------------------------------------------------
    # Projects and workspace
    # ------------------------------------------------------------------

    def project_folders(self) -> Dict[str, str]:
        """Return ``{project_gid: vault-relative folder}``."""
        with self._lock:
            return dict(self._data["project_folders"])

    def set_project_folder(self, project_id: str, folder: str) -> None:
        with self._lock:
            self._data["project_folders"][project_id] = folder

    @property
    def workspace_id(self) -> Optional[str]:
        with self._lock:
            return self._data["workspace_id"]

    @workspace_id.setter
    def workspace_id(self, value: str) -> None:
        with self._lock:
            self._data["workspace_id"] = value

    @property
    def mode(self) -> Optional[str]:
        with self._lock:
            return self._data["mode"]

    @mode.setter
    def mode(self, value: str) -> None:
        with self._lock:
            self._data["mode"] = value

    def relocate(self, old_folder: str, new_folder: str) -> None:
        """Adjust stored paths after a whole folder was moved."""
        prefix = f"{old_folder}/"

        def moved(path: str) -> str:
            if path.startswith(prefix):
                return f"{new_folder}/{path[len(prefix):]}"
            return path

        with self._lock:
            attachments = self._data["downloaded_attachments"]
            for key, path in attachments.items():
                attachments[key] = moved(path)
            references = self._data["reference_files"]
            for key, path in references.items():
                references[key] = moved(path)
            for record in self._data["exported_tasks"].values():
                if "file" in record:
                    record["file"] = moved(record["file"])

    # ------------------------------------------------------------------
    # Conflict copies
    # ------------------------------------------------------------------

    def add_conflict(self, conflict: Dict[str, str]) -> None:
        with self._lock:
            self._data["conflicts"].append(conflict)

    def conflicts(self) -> List[Dict[str, str]]:
        with self._lock:
            return list(self._data["conflicts"])

    # ------------------------------------------------------------------
    # Reference files (task shown in a second project)
    # ------------------------------------------------------------------

    def get_reference_path(self, task_id: str, project_id: str) -> Optional[str]:
        with self._lock:
            return self._data["reference_files"].get(f"{task_id}:{project_id}")

    def references(self) -> List[Tuple[str, str, str]]:
        """Return ``(task_gid, project_gid, path)`` of all reference files."""
        with self._lock:
            return [
                (*key.split(":", 1), path)
                for key, path in self._data["reference_files"].items()
            ]

    def remove_reference(self, task_id: str, project_id: str) -> None:
        with self._lock:
            self._data["reference_files"].pop(f"{task_id}:{project_id}", None)

    def get_reference_hash(self, task_id: str, project_id: str) -> Optional[str]:
        with self._lock:
            return self._data["reference_hashes"].get(f"{task_id}:{project_id}")

    def set_reference_hash(self, task_id: str, project_id: str, value: str) -> None:
        with self._lock:
            self._data["reference_hashes"][f"{task_id}:{project_id}"] = value

    def set_reference_path(self, task_id: str, project_id: str, path: str) -> None:
        with self._lock:
            self._data["reference_files"][f"{task_id}:{project_id}"] = path

    # ------------------------------------------------------------------
    # Attachments
    # ------------------------------------------------------------------

    def is_attachment_downloaded(self, attachment_id: str) -> bool:
        """Return ``True`` if *attachment_id* was downloaded in a previous run."""
        with self._lock:
            return attachment_id in self._data["downloaded_attachments"]

    def get_attachment_path(self, attachment_id: str) -> Optional[str]:
        """Return the stored relative path for *attachment_id*, or ``None``."""
        with self._lock:
            return self._data["downloaded_attachments"].get(attachment_id)

    def mark_attachment_downloaded(
        self, attachment_id: str, relative_path: str
    ) -> None:
        """Record the *relative_path* for a downloaded attachment."""
        with self._lock:
            self._data["downloaded_attachments"][attachment_id] = relative_path

    def mark_attachment_linked(self, attachment_id: str) -> None:
        """Record a file hosted outside Asana; there is nothing to download."""
        with self._lock:
            if attachment_id not in self._data["linked_attachments"]:
                self._data["linked_attachments"].append(attachment_id)

    def count_linked_attachments(self) -> int:
        with self._lock:
            return len(self._data["linked_attachments"])

    def count_downloaded_attachments(self, vault_path: Path) -> int:
        """Downloaded attachments whose file is still in the vault."""
        with self._lock:
            paths = set(self._data["downloaded_attachments"].values())
        return sum((vault_path / path).is_file() for path in paths)

    # ------------------------------------------------------------------
    # Metadata
    # ------------------------------------------------------------------

    def update_last_sync(self) -> None:
        """Set ``last_sync`` to the current UTC ISO-8601 timestamp."""
        with self._lock:
            self._data["last_sync"] = datetime.now().isoformat()

    def update_last_run(self) -> None:
        """Set ``last_run`` to the current UTC ISO-8601 timestamp."""
        with self._lock:
            self._data["last_run"] = datetime.now().isoformat()
