"""
YAML frontmatter for exported files.
"""

import re
from datetime import date
from typing import Any, Dict, Optional, Tuple

import yaml

from src.utils.files import is_cut_name

# Maintained by the enhancer: kept across re-exports and ignored for conflicts
ENHANCER_FIELDS = ("tags", "related")

_FRONTMATTER = re.compile(r"\A---\n(.*?)^---\n", re.DOTALL | re.MULTILINE)


# Property names a custom field must not take in a migrated vault
_RESERVED = frozenset({
    "asana_gid", "asana_url", "asana_project_gid", "asana_tags", "type", "status",
    "project", "section", "assignee", "due", "start", "done", "created", "modified",
    "completed_at", "removed_detected_at", "original_project", "tags", "related",
    "cover", "blocked_by", "blocks", "title", "aliases", "cssclasses", "link",
    "subtasks",
})


# Asana files every task without a section under one of these.  The names are
# not documented by Asana.
_DEFAULT_SECTIONS = frozenset({"", "(no section)", "untitled section"})


def real_section(name: Optional[str]) -> Optional[str]:
    """``None`` for Asana's default section, else *name*."""
    if (name or "").strip().casefold() in _DEFAULT_SECTIONS:
        return None
    return name


def property_name(field_name: str) -> str:
    """``"Aufwand Stunden"`` → ``"aufwand_stunden"``."""
    key = "_".join(field_name.lower().split())
    return f"feld_{key}" if key in _RESERVED else key


def _field_value(field: Dict[str, Any]) -> Any:
    kind = field.get("resource_subtype") or field.get("type")
    if kind == "people":
        return None
    if kind == "number" and field.get("number_value") is not None:
        return field["number_value"]
    if kind == "date" and field.get("date_value"):
        value = field["date_value"]
        return _as_date((value.get("date") or value.get("date_time") or "")[:10])
    if kind == "multi_enum":
        return [v["name"] for v in field.get("multi_enum_values") or [] if v.get("name")]
    if kind == "enum" and field.get("enum_value"):
        return field["enum_value"].get("name")
    return field.get("display_value") or field.get("text_value")


def flat_fields(custom_fields: Optional[list]) -> Dict[str, Any]:
    """Return one property per custom field that has a value."""
    result: Dict[str, Any] = {}
    for field in custom_fields or []:
        value = _field_value(field)
        if not field.get("name") or value in (None, "", []):
            continue
        base = key = property_name(field["name"])
        counter = 1
        while key in result:
            counter += 1
            key = f"{base}_{counter}"
        result[key] = value
    return result


def build_migrate_frontmatter(
    task: Dict[str, Any],
    project_name: str,
    section: Optional[str],
    kind: str = "task",
    cover: Optional[str] = None,
    link: Optional[str] = None,
    subtasks: Optional[list] = None,
) -> Dict[str, Any]:
    """Frontmatter of a migrated file: no persons, one property per field."""
    due = task.get("due_on") or (task.get("due_at") or "")[:10]
    status = "completed" if task.get("completed") else "open"
    data = {
        "asana_gid": str(task.get("gid") or "") or None,
        "asana_url": task.get("permalink_url") or None,
        # The full name, if the filename holds only its beginning
        "aliases": [task["name"]] if is_cut_name(task.get("name") or "") else None,
        "type": kind,
        "status": None if kind == "note" else status,
        "project": project_name or None,
        "section": real_section(section),
        "due": _as_date(due),
        "start": _as_date(task.get("start_on") or (task.get("start_at") or "")[:10]),
        "done": _as_date((task.get("completed_at") or "")[:10]),
        "created": task.get("created_at") or None,
        "modified": task.get("modified_at") or None,
        "completed_at": task.get("completed_at") or None,
        "link": link,
        # Open of all direct subtasks, for the cards
        "subtasks": (
            f"{sum(not s.get('completed') for s in subtasks)}/{len(subtasks)}"
            if subtasks else None
        ),
        "tags": [
            "-".join(t["name"].split()).replace("#", "")
            for t in task.get("tags") or [] if t.get("name")
        ],
        "cover": cover,
        **flat_fields(task.get("custom_fields")),
    }
    for key, source in (("blocked_by", "dependencies"), ("blocks", "dependents")):
        # Turned into wikilinks after all tasks are written
        data[key] = [
            f"https://app.asana.com/0/0/{d['gid']}"
            for d in task.get(source) or [] if d.get("gid")
        ]
    return {k: v for k, v in data.items() if v not in (None, "", [], {})}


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
