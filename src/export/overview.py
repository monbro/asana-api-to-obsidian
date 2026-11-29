"""
The overview for Obsidian's core plugin "Bases", built from the frontmatter.

Created once; afterwards it belongs to the user.
"""

import yaml

from src.config import ARCHIVE_DIR

OVERVIEW_FILENAME = "Übersicht.base"

_COLUMNS = ["file.name", "project", "section", "assignee", "due"]
_OPEN = 'status == "open"'
_HAS_DUE = "!due.isEmpty()"


def _view(name, filters, **extra):
    return {
        "type": "table",
        "name": name,
        "filters": {"and": filters},
        **extra,
        "order": _COLUMNS,
    }


def overview_base() -> str:
    data = {
        "filters": {"and": ['type == "task"', f'!file.inFolder("{ARCHIVE_DIR}")']},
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
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
