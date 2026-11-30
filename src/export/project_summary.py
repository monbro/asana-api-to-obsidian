"""
The state of a project, written once onto its page in a migrated vault.
"""

from dataclasses import dataclass
from datetime import date
from typing import Collection, Dict, List, Optional, Tuple

from src.export.frontmatter import real_section
from src.export.run import Project

_QUIET_AFTER_DAYS = 365


@dataclass(frozen=True)
class ProjectSummary:
    status: str
    """``active``, ``someday`` or ``archived``."""
    open_tasks: int
    section_count: int
    sections: List[Tuple[Optional[str], int, bool]]
    """``(name or None, open tasks, on hold)`` in Asana's order."""


def _status(project: Project) -> str:
    if project.data.get("archived"):
        return "archived"
    # A project's own timestamp need not move when its tasks change
    stamps = [project.data.get("modified_at")]
    stamps += [t.get("modified_at") for t in project.tasks]
    newest = max((s for s in stamps if s), default=None)
    if not newest:
        return "active"
    age = date.today() - date.fromisoformat(newest[:10])
    return "someday" if age.days > _QUIET_AFTER_DAYS else "active"


def _section_of(task: Dict, project_gid: str) -> Optional[str]:
    for membership in task.get("memberships") or []:
        if (membership.get("project") or {}).get("gid") == project_gid:
            return (membership.get("section") or {}).get("name")
    return None


def summarize(project: Project, hold_sections: Collection[str]) -> ProjectSummary:
    names = list(dict.fromkeys(
        n for s in project.sections if (n := real_section(s.get("name")))
    ))
    counts: Dict[Optional[str], int] = dict.fromkeys(names, 0)
    open_tasks = [t for t in project.tasks if not t.get("completed")]
    for task in open_tasks:
        name = real_section(_section_of(task, project.gid))
        counts[name] = counts.get(name, 0) + 1
    rows = [(name, count, name in hold_sections) for name, count in counts.items() if name]
    if counts.get(None):
        rows.append((None, counts[None], False))
    return ProjectSummary(_status(project), len(open_tasks), len(names), rows)
