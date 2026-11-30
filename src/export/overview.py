"""
Overviews for Obsidian's core plugin "Bases", built from the frontmatter, and
the start page of a migrated vault.

All of them are created once; afterwards they belong to the user.
"""

from typing import Dict, List, Optional, Tuple

import yaml

from src.config import ARCHIVE_DIR

OVERVIEW_FILENAME = "Übersicht.base"
BOARD_FILENAME = "Board.base"
START_FILENAME = "Start.md"

_COLUMNS = ["file.name", "project", "section", "assignee", "due"]
_OPEN = 'status == "open"'
_HAS_DUE = "!due.isEmpty()"
_IS_TASK = 'type == "task"'
_NOT_ARCHIVED = f'!file.inFolder("{ARCHIVE_DIR}")'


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


def migrate_overview_base() -> str:
    columns = ["file.name", "project", "section", "due"]
    tasks = (_IS_TASK, _OPEN)

    def view(name, filters, **extra):
        return _view(name, filters, list(extra.pop("columns", columns)), **extra)

    data = {
        # Notes have their own view, so the type is filtered per view
        "filters": {"and": [_NOT_ARCHIVED]},
        "formulas": {
            "tage_ueberfaellig":
                'if(due, ((number(today()) - number(due)) / 86400000).round(), "")',
        },
        "views": [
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
            view(
                "Offen je Projekt",
                tasks,
                groupBy={"property": "note.project", "direction": "ASC"},
            ),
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


def board_base(sections: List[str]) -> str:
    """The Kanban board of one project, columns in Asana's order."""
    columns: List[Optional[str]] = list(dict.fromkeys(s for s in sections if s))
    order = ["file.name", "due", "start"]
    data = {
        # "this" is the file showing the base: the board itself or the README
        "filters": {"and": ["file.inFolder(this.file.folder)", _IS_TASK, _OPEN]},
        "views": [
            {
                "type": "kanban",
                "name": "Board",
                "groupBy": {"property": "note.section", "direction": "ASC"},
                "groupOrder": [*columns, None],  # None: tasks without section
                "order": list(order),
            },
            {"type": "table", "name": "Tabelle", "order": [*order, "section", "status"]},
        ],
    }
    return _dump(data)


def start_page(projects: List[Tuple[str, str]]) -> str:
    """*projects* are ``(wikilink, folder)`` pairs of the project pages."""
    blocks = ["# Start"]
    for heading, view in (
        ("Heute", "Heute fällig"),
        ("Überfällig", "Überfällig"),
        ("Nächste 7 Tage", "Nächste 7 Tage"),
    ):
        blocks.append(f"## {heading}\n\n![[{OVERVIEW_FILENAME}#{view}]]")
    if projects:
        links = "\n".join(f"- {link}" for link, _ in projects)
        blocks.append(f"## Projekte\n\n{links}")
    blocks.append(f"## Zuletzt geändert\n\n![[{OVERVIEW_FILENAME}#Kürzlich geändert]]")
    return "\n\n".join(blocks) + "\n"
