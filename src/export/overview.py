"""
Overviews for Obsidian's core plugin "Bases", built from the frontmatter, and
the start page of a migrated vault.

All of them are created once; afterwards they belong to the user.
"""

import json
from typing import Collection, Dict, List, Sequence

import yaml

from src.config import ARCHIVE_DIR, TEMPLATE_DIR

OVERVIEW_FILENAME = "Übersicht.base"
BOARD_FILENAME = "Board.base"
START_FILENAME = "Start.md"
PROJECTS_FILENAME = "Projekte.base"
TASK_TEMPLATE_PATH = f"{TEMPLATE_DIR}/Task.md"

# For files made outside a board: without type and status no view shows them
TASK_TEMPLATE = """---
type: task
status: open
project:
---
"""

_COLUMNS = ["file.name", "project", "section", "assignee", "due"]
_OPEN = 'status == "open"'
_HAS_DUE = "!due.isEmpty()"
_IS_TASK = 'type == "task"'
_NOT_ARCHIVED = f'!file.inFolder("{ARCHIVE_DIR}")'
# "modified" is Asana's timestamp, kept as text; the first 10 characters are the day
_UNTOUCHED = (
    "!note.modified.isEmpty()",
    'date(note.modified.toString().slice(0, 10)) < today() - "1y"',
)
# Shown on the cards of a board, if the project's tasks have them
_CARD_PROPERTIES = ("due", "start", "link", "subtasks", "tags")


def _view(name, filters, columns=_COLUMNS, kind="table", **extra):
    return {
        "type": kind,
        "name": name,
        "filters": {"and": filters},
        **extra,
        "order": columns,
    }


def _dump(data: Dict) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def overview_base() -> str:
    data = {
        "filters": {"and": [_IS_TASK, _NOT_ARCHIVED]},
        "views": [
            _view(
                "Offen je Projekt",
                [_OPEN],
                groupBy={"property": "note.project", "direction": "ASC"},
            ),
            _view("Überfällig", [_OPEN, _HAS_DUE, "due < today()"]),
            _view(
                "Nächste 7 Tage",
                [_OPEN, _HAS_DUE, "due >= today()", 'due <= today() + "7d"'],
            ),
            _view("Erledigt", ['status == "completed"']),
        ],
    }
    return _dump(data)


def migrate_overview_base(hold_sections: Sequence[str] = ()) -> str:
    columns = ["file.name", "project", "section", "due"]
    tasks = (_IS_TASK, _OPEN)

    def view(name, filters, **extra):
        return _view(name, list(filters), list(extra.pop("columns", columns)), **extra)

    def group_by(prop):
        return {"property": prop, "direction": "ASC"}

    # Not by "project": "+ New" on a board leaves that property empty
    by_project = group_by("file.folder")

    held, not_held = [], []
    if hold_sections:
        names = json.dumps(list(dict.fromkeys(hold_sections)), ensure_ascii=False)
        held = [f"{names}.contains(section)"]
        not_held = [f"!{held[0]}"]
    active = (*tasks, *not_held)
    on_hold = (
        [view("Zurückgestellt", [*tasks, *held], groupBy=by_project)]
        if held else []
    )

    data = {
        # Notes have their own view, so the type is filtered per view
        "filters": {"and": [_NOT_ARCHIVED, f'!file.inFolder("{TEMPLATE_DIR}")']},
        "formulas": {
            "tage_ueberfaellig":
                'if(due, ((number(today()) - number(due)) / 86400000).round(), "")',
        },
        "views": [
            view("Offen je Projekt", active, groupBy=dict(by_project)),
            view("Heute fällig", [*tasks, _HAS_DUE, "due == today()"]),
            view(
                "Überfällig",
                [*tasks, _HAS_DUE, "due < today()"],
                columns=[*columns, "formula.tage_ueberfaellig"],
            ),
            view(
                "Nächste 7 Tage",
                [*tasks, _HAS_DUE, "due > today()", 'due <= today() + "7d"'],
            ),
            view("Ohne Datum", [*tasks, "due.isEmpty()"]),
            view("Offen je Abschnitt", active, groupBy=group_by("note.section")),
            view(
                "Lange nicht angefasst",
                [*active, *_UNTOUCHED],
                columns=["file.name", "project", "section", "modified"],
            ),
            *on_hold,
            view(
                "Erledigt (30 Tage)",
                [_IS_TASK, "!done.isEmpty()", 'done >= today() - "30d"'],
                columns=["file.name", "project", "done"],
            ),
            view(
                "Notizen",
                ['type == "note"'],
                columns=["file.name", "project", "section"],
                kind="cards",
            ),
            view(
                "Kürzlich geändert",
                [
                    {"or": [_IS_TASK, 'type == "note"']},
                    'file.mtime > now() - "7d"',
                ],
                columns=["file.name", "project", "file.mtime"],
            ),
        ],
    }
    return _dump(data)


def board_base(
    sections: List[str],
    properties: Collection[str] = (),
    hold_sections: Collection[str] = (),
) -> str:
    """The Kanban board of one project, columns in Asana's order.

    Args:
        sections:      Section names without Asana's default section.
        properties:    Properties at least one open task of the project has.
        hold_sections: Sections that mean "on hold"; they come last.
    """
    columns = sorted(
        dict.fromkeys(s for s in sections if s), key=lambda s: s in hold_sections
    )
    order = ["file.name", *(p for p in _CARD_PROPERTIES if p in properties)]
    data = {
        # "this" is the file showing the base: the board itself or the README.
        # "+ New" fills a new card from the equality filters: keep them.
        "filters": {"and": ["file.inFolder(this.file.folder)", _IS_TASK, _OPEN]},
        "views": [
            {
                "type": "kanban",
                "name": "Board",
                "groupBy": {"property": "note.section", "direction": "ASC"},
                # None: tasks without section, the inbox of the project
                "groupOrder": [None, *columns],
                "order": list(order),
            },
            {"type": "table", "name": "Tabelle", "order": [*order, "section", "status"]},
        ],
    }
    return _dump(data)


def projects_base() -> str:
    """All project pages; projects added later show up by themselves."""
    # Every project page is called README: show the project's name instead
    columns = ["formula.projekt", "projekt_status", "offene_tasks", "abschnitte"]
    data = {
        "filters": {"and": ['type == "project"']},
        "formulas": {"projekt": "file.asLink(title)"},
        "views": [
            _view(
                "Aktive Projekte",
                ['projekt_status == "active"'],
                columns=["formula.projekt", "offene_tasks"],
                kind="cards",
            ),
            {"type": "table", "name": "Alle Projekte", "order": columns},
        ],
    }
    return _dump(data)


def start_page() -> str:
    blocks = ["# Start"]
    for heading, view in (
        ("Heute", "Heute fällig"),
        ("Überfällig", "Überfällig"),
        ("Nächste 7 Tage", "Nächste 7 Tage"),
    ):
        blocks.append(f"## {heading}\n\n![[{OVERVIEW_FILENAME}#{view}]]")
    blocks.append(f"## Projekte\n\n![[{PROJECTS_FILENAME}#Aktive Projekte]]")
    blocks.append(f"## Zuletzt geändert\n\n![[{OVERVIEW_FILENAME}#Kürzlich geändert]]")
    return "\n\n".join(blocks) + "\n"
