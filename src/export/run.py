"""
Data collected during one export run: what was loaded and what happened.
"""

import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class ExportResult(Enum):
    """Outcome of one export run."""

    OK = "ok"
    PARTIAL = "partial"
    FATAL = "fatal"
    INTERRUPTED = "interrupted"


@dataclass
class Project:
    """A project to export together with its completely loaded content."""

    data: Dict
    folder: str
    tasks: List[Dict] = field(default_factory=list)
    sections: List[Dict] = field(default_factory=list)
    status: Optional[Dict] = None
    statuses: List[Dict] = field(default_factory=list)

    @property
    def gid(self) -> str:
        return self.data["gid"]

    @property
    def name(self) -> str:
        return self.data.get("name") or "Untitled"


_COUNTERS = (
    "projects_exported",
    "projects_failed",
    "tasks_new",
    "tasks_updated",
    "tasks_unchanged",
    "tasks_skipped_completed",
    "tasks_skipped_conflict",
    "tasks_failed",
    "reference_files",
    "attachments_downloaded",
    "attachments_skipped",
    "attachments_linked",
)

_LISTS = (
    "failures",
    "conflicts",
    "overwritten",
    "archived",
    "would_archive",
    "moved",
    "planned_new",
    "planned_update",
    "skipped_local",
    "foreign_people",
    "unknown_hold_sections",
)


class RunLog:
    """Thread-safe counters and event lists."""

    def __init__(self) -> None:
        self.stats: Dict[str, int] = {key: 0 for key in _COUNTERS}
        self.events: Dict[str, List] = {key: [] for key in _LISTS}
        self._lock = threading.Lock()

    def count(self, key: str) -> None:
        with self._lock:
            self.stats[key] += 1

    def add(self, key: str, item) -> None:
        with self._lock:
            self.events[key].append(item)

    def failure(
        self, gid: str, name: str, project: str, stage: str, error: Exception
    ) -> None:
        self.add(
            "failures",
            {
                "gid": gid,
                "name": name,
                "project": project,
                "stage": stage,
                "error": str(error),
            },
        )
