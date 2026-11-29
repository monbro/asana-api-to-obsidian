"""
YAML frontmatter for exported files.
"""

import re
from datetime import date
from typing import Any, Dict, Optional, Tuple

import yaml

# Maintained by the enhancer: kept across re-exports and ignored for conflicts
ENHANCER_FIELDS = ("tags", "related")

_FRONTMATTER = re.compile(r"\A---\n(.*?)^---\n", re.DOTALL | re.MULTILINE)


def build_task_frontmatter(
    task: Dict[str, Any],
    project_name: str,
    section: Optional[str],
    kind: str = "task",
) -> Dict[str, Any]:
    """Return the frontmatter fields of a task or reference file, in order."""
    due = task.get("due_on") or (task.get("due_at") or "")[:10]
    custom_fields = {
        f["name"]: f.get("display_value")
        for f in task.get("custom_fields") or []
        if f.get("name") and f.get("display_value") not in (None, "")
    }
    return without_empty({
        "asana_gid": str(task.get("gid") or "") or None,
        "asana_url": task.get("permalink_url") or None,
        "type": kind,
        "status": "completed" if task.get("completed") else "open",
        "project": project_name or None,
        "section": section or None,
        "assignee": (task.get("assignee") or {}).get("name") or None,
        "due": _as_date(due),
        "start": _as_date(task.get("start_on")),
        "created": task.get("created_at") or None,
        "modified": task.get("modified_at") or None,
        "completed_at": task.get("completed_at") or None,
        "asana_tags": [t["name"] for t in task.get("tags") or [] if t.get("name")],
        "custom_fields": custom_fields,
        "tags": ["asana"],
        "related": [],
    })


def without_empty(data: Dict[str, Any]) -> Dict[str, Any]:
    """Drop properties without a value; Obsidian would show them as "Empty"."""
    return {k: v for k, v in data.items() if v not in (None, "", [], {})}


def _as_date(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def render_frontmatter(data: Dict[str, Any]) -> str:
    """Render *data* as a frontmatter block including both ``---`` lines."""
    body = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=10**6)
    return f"---\n{body}---\n"


def parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str]:
    """Split *text* into frontmatter data and the rest.

    Without readable frontmatter the result is ``({}, text)``.
    """
    match = _FRONTMATTER.match(text)
    if not match:
        return {}, text
    try:
        data = yaml.safe_load(match.group(1))
    except (yaml.YAMLError, ValueError):
        return {}, text
    if not isinstance(data, dict):
        return {}, text
    return data, text[match.end():]
