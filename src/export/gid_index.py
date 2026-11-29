"""
Find exported files again by their Asana GID.

Used when a file is no longer where the state says it is (moved or renamed by
the user or the enhancer) and to rebuild a lost state file.
"""

import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from src.config import ARCHIVE_DIR, SKIP_FILENAMES
from src.export.frontmatter import parse_frontmatter

logger = logging.getLogger(__name__)

_SKIP_DIRS = frozenset({".obsidian", "_Backups", "_Reports"})
_CONFLICT_MARKERS = ("_CONFLICT_", "(Asana-Konflikt")

# Inside the "Details" callout the line is quoted
_ID_LINE = re.compile(r"^(?:> )?- \*\*Asana ID\*\*: `([^`\n]+)`", re.MULTILINE)


@dataclass(frozen=True)
class Reference:
    """Identity of a cross-project reference file."""

    task_gid: str
    project_gid: str


class GidIndex:
    """Lazy map from GID to file, built once from all markdown files."""

    def __init__(self, vault_path: Path) -> None:
        self._vault = vault_path
        self._lock = threading.Lock()
        self._tasks: Optional[Dict[str, Path]] = None
        self._references: Dict[Reference, Path] = {}

    @property
    def tasks(self) -> Dict[str, Path]:
        """All task files found in the vault."""
        return self._build()[0]

    @property
    def references(self) -> Dict[Reference, Path]:
        """All reference files found in the vault."""
        return self._build()[1]

    def find_task(self, task_gid: str) -> Optional[Path]:
        return self._existing(self.tasks.get(task_gid))

    def find_reference(self, task_gid: str, project_gid: str) -> Optional[Path]:
        return self._existing(self.references.get(Reference(task_gid, project_gid)))

    @staticmethod
    def _existing(path: Optional[Path]) -> Optional[Path]:
        return path if path and path.exists() else None

    def _build(self) -> Tuple[Dict[str, Path], Dict[Reference, Path]]:
        with self._lock:
            if self._tasks is None:
                self._tasks = {}
                # Live files first: they win over archived ones
                paths = sorted(
                    self._vault.rglob("*.md"),
                    key=lambda p: (ARCHIVE_DIR in p.relative_to(self._vault).parts, p),
                )
                for path in paths:
                    self._add(path)
            return self._tasks, self._references

    def _add(self, path: Path) -> None:
        parts = path.relative_to(self._vault).parts
        if _SKIP_DIRS.intersection(parts[:-1]) or path.name in SKIP_FILENAMES:
            return
        if any(marker in path.name for marker in _CONFLICT_MARKERS):
            return
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("Could not read %s: %s", path, exc)
            return

        data, _ = parse_frontmatter(text)
        gid = str(data.get("asana_gid") or "")

        if data.get("type") == "reference":
            project_gid = str(data.get("asana_project_gid") or "")
            if gid and project_gid:
                self._references.setdefault(Reference(gid, project_gid), path)
            return
        if data.get("type") == "project":
            return

        if not gid:
            # A file merged from several tasks must not be taken for one of them
            ids = set(_ID_LINE.findall(text))
            gid = ids.pop() if len(ids) == 1 else None
        if not gid:
            return
        if gid in self._tasks:
            logger.warning(
                "Task %s appears in two files, using %s (not %s).",
                gid, self._tasks[gid], path,
            )
            return
        self._tasks[gid] = path
