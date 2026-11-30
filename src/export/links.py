"""
Turn Asana links into wikilinks where the target is in the vault.

URL forms (``<n>`` is a number):

- ``app.asana.com/0/<project>/<task>``, ``…/0/0/<task>``, optionally ``/f``
- ``app.asana.com/0/<project>[/list|board|…]``
- ``app.asana.com/1/<workspace>/project/<project>/task/<task>``
- ``app.asana.com/1/<workspace>/task/<task>``
- ``app.asana.com/1/<workspace>/project/<project>[/list|board|…]``
"""

import re
from typing import Callable, Optional, Tuple

from src.export.frontmatter import parse_frontmatter, render_frontmatter

TASK = "task"
PROJECT = "project"

_VIEWS = "list|board|timeline|calendar|overview|dashboard|messages|files|gantt|workflow|note"
_END = r"(?=$|[?#])"
_PATTERNS = (
    (TASK, re.compile(rf"/0/\d+/(\d+)(?:/f)?/?{_END}")),
    (TASK, re.compile(rf"/1/\d+/(?:project/\d+/)?task/(\d+)(?:/comment/\d+)?/?{_END}")),
    (PROJECT, re.compile(rf"/1/\d+/project/(\d+)(?:/(?:{_VIEWS})(?:/\d+)?)?/?{_END}")),
    (PROJECT, re.compile(rf"/0/([1-9]\d*)(?:/(?:{_VIEWS}))?/?{_END}")),
)
_HOST = "https://app.asana.com"

_URL = r"https://app\.asana\.com/[^\s<>()\[\]\"'`|]+"
# In this order: code (kept), [label](<url>), [label](url), <url>, bare url
_LINK = re.compile(
    # Code blocks may be indented (subtasks) or quoted (comments)
    r"(?P<code>^[> \t]*```.*?^[> \t]*```|`[^`\n]*`)"
    r"|(?<!!)\[(?P<label>[^\]\n]*)\]\((?:<(?P<angled>[^>\n]+)>|(?P<plain>[^()\s]+))\)"
    rf"|<(?P<auto>{_URL})>"
    rf"|(?P<bare>{_URL})",
    re.MULTILINE | re.DOTALL,
)
# Properties that hold links to other tasks
LINK_PROPERTIES = ("blocked_by", "blocks")

# For the "link" property: a markdown link or a bare URL
_ANY_LINK = re.compile(
    r"!?\[[^\]\n]*\]\((?:<(?P<angled>https?://[^>\n]+)>|(?P<plain>https?://[^()\s]+))\)"
    r"|<?(?P<bare>https?://[^\s<>\"'`]+)>?"
)
_LINE_MARKERS = re.compile(r"\A(?:[\s>*_#-]|\d+\.\s)*")
# A description with no more text than this besides its links "is a link"
_LINK_ONLY_CHARS = 40


def _url_of(match: re.Match) -> str:
    url = match["angled"] or match["plain"]
    if url:
        return url
    url = match["bare"].rstrip(".,;:!?*_~")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1].rstrip(".,;:!?")
    return url


def main_link(description: str) -> Optional[str]:
    """The external link a description is about, if it is about one.

    That is: the description starts with a link or has little text besides its
    links.  Asana links do not count; they are dead once Asana is gone.
    """
    matches = list(_ANY_LINK.finditer(description))
    if not matches:
        return None
    start = _LINE_MARKERS.match(description).end()
    rest = "".join(_ANY_LINK.sub("", description).split())
    if matches[0].start() > start and len(rest) > _LINK_ONLY_CHARS:
        return None
    for match in matches:
        url = _url_of(match)
        if not url.startswith(_HOST):
            return url
    return None


Resolver = Callable[[str, str], Optional[Tuple[str, str]]]
"""``(kind, gid)`` → ``(vault-relative markdown file, name)`` or ``None``."""


def parse_asana_url(url: str) -> Optional[Tuple[str, str]]:
    """Return ``(kind, gid)`` for a link to a task or project."""
    if not url.startswith(f"{_HOST}/"):
        return None
    rest = url[len(_HOST):]
    for kind, pattern in _PATTERNS:
        match = pattern.match(rest)
        if match:
            return kind, match.group(1)
    return None


def _wikilink(path: str, name: str, in_table: bool = False) -> str:
    target = path[:-3] if path.endswith(".md") else path
    alias = " ".join(name.split()).translate(str.maketrans("[]|", "()-"))
    separator = "\\|" if in_table else "|"
    return f"[[{target}{separator}{alias}]]"


def _rewrite_body(body: str, resolve: Resolver) -> str:
    def replace(match: re.Match) -> str:
        if match["code"]:
            return match[0]
        url = match["angled"] or match["plain"] or match["auto"] or match["bare"]
        tail = ""
        if match["bare"]:  # punctuation after a bare URL is not part of it
            stripped = url.rstrip(".,;:!")
            url, tail = stripped, url[len(stripped):]
        parsed = parse_asana_url(url)
        target = resolve(*parsed) if parsed else None
        if not target:
            return match[0]
        path, name = target
        label = match["label"]
        if label and label != url:
            name = label
        line_start = body.rfind("\n", 0, match.start()) + 1
        in_table = body.startswith("|", line_start)
        return _wikilink(path, name, in_table) + tail

    return _LINK.sub(replace, body)


def rewrite_links(text: str, resolve: Resolver) -> str:
    """Return *text* with wikilinks.  ``asana_url`` in the frontmatter stays."""
    data, body = parse_frontmatter(text)
    new_body = _rewrite_body(body, resolve)

    changed = False
    for key in LINK_PROPERTIES:
        values = []
        for value in data.get(key) or []:
            parsed = parse_asana_url(str(value))
            target = resolve(*parsed) if parsed else None
            if target:
                value, changed = _wikilink(*target), True
            values.append(value)
        if data.get(key):
            data[key] = values

    if changed:
        return render_frontmatter(data) + new_body
    return text[: len(text) - len(body)] + new_body
