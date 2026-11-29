"""
Protected zones inside exported files.

Everything between a zone's markers survives re-exports and does not count as a
local edit.  ``enhancer`` belongs to the vault enhancer, ``user`` to the user.
"""

import re
from typing import Dict, Optional, Tuple

from src.export.frontmatter import (
    ENHANCER_FIELDS,
    parse_frontmatter,
    render_frontmatter,
)

ZONE_NAMES = ("enhancer", "user")

ENHANCER_ZONE = "<!-- enhancer:start -->\n<!-- enhancer:end -->\n"
USER_ZONE = "## Eigene Notizen\n<!-- user:start -->\n<!-- user:end -->\n"


def _span(text: str, name: str) -> Optional[Tuple[int, int]]:
    """Return start and end of the content of the last zone called *name*.

    The last one counts because Asana content above may quote the markers.
    """
    starts = list(re.finditer(rf"^<!-- {name}:start -->[ \t]*\n", text, re.MULTILINE))
    if not starts:
        return None
    begin = starts[-1].end()
    end = re.compile(rf"^<!-- {name}:end -->", re.MULTILINE).search(text, begin)
    return (begin, end.start()) if end else None


def extract_zones(text: str) -> Dict[str, str]:
    """Return the content of every zone present in *text*."""
    zones = {}
    for name in ZONE_NAMES:
        span = _span(text, name)
        if span:
            zones[name] = text[span[0]:span[1]]
    return zones


def set_zone(text: str, name: str, content: str) -> str:
    """Replace the content of a zone, appending the zone if *text* has none."""
    if content and not content.endswith("\n"):
        content += "\n"
    span = _span(text, name)
    if span:
        return text[:span[0]] + content + text[span[1]:]
    if text and not text.endswith("\n"):
        text += "\n"
    return f"{text}\n<!-- {name}:start -->\n{content}<!-- {name}:end -->\n"


def apply_zones(new_text: str, zones: Dict[str, str]) -> str:
    """Put previously extracted zone contents into *new_text*."""
    for name, content in zones.items():
        if content:
            new_text = set_zone(new_text, name, content)
    return new_text


def strip_zones(text: str) -> str:
    """Return *text* with all zones emptied."""
    for name in ZONE_NAMES:
        span = _span(text, name)
        if span:
            text = text[:span[0]] + text[span[1]:]
    return text


def merge_preserved(new_text: str, old_text: str) -> str:
    """Carry zones and enhancer frontmatter fields from *old_text* over."""
    old_data, old_body = parse_frontmatter(old_text)
    new_data, new_body = parse_frontmatter(new_text)
    kept = {k: old_data[k] for k in ENHANCER_FIELDS if old_data.get(k)}
    if kept:
        new_data.update(kept)
        new_text = render_frontmatter(new_data) + new_body
    return apply_zones(new_text, extract_zones(old_body))


def hashable_text(text: str) -> str:
    """Return the part of *text* in which a change counts as a local edit."""
    data, body = parse_frontmatter(text)
    for field in ENHANCER_FIELDS:
        data.pop(field, None)
    head = render_frontmatter(data) if data else ""
    return head + strip_zones(body)
