"""
Sections a migrated vault treats as "on hold".

Section names differ from project to project, so the user picks them in the
configuration (``[umzug] hold_sections``); nothing is guessed.  A task there is
still open: the bases recognise it by its section.
"""

import json
from typing import Iterable, List, Tuple

_SUGGESTIVE = ("hold", "später", "irgendwann", "someday", "remember")


def _suggested(name: str) -> bool:
    return any(word in name.casefold() for word in _SUGGESTIVE)


def toml_block(projects: Iterable[Tuple[str, List[str]]]) -> str:
    """A configuration block listing all sections, each commented out.

    Args:
        projects: ``(project name, section names)``.
    """
    lines = ["[umzug]", "hold_sections = ["]
    for project, sections in projects:
        names = sorted(dict.fromkeys(sections), key=lambda n: not _suggested(n))
        if not names:
            continue
        lines.append(f"  # {' '.join(project.split())}")
        for name in names:
            mark = "  # Vorschlag" if _suggested(name) else ""
            # A JSON string is a valid TOML basic string
            lines.append(f"  # {json.dumps(name, ensure_ascii=False)},{mark}")
    lines.append("]")
    return "\n".join(lines) + "\n"


def unknown_names(wanted: Iterable[str], sections: Iterable[str]) -> List[str]:
    """Configured names that no project has: probably typos."""
    known = set(sections)
    return [name for name in dict.fromkeys(wanted) if name not in known]
