"""
Turn Asana's rich text (``html_notes``, ``html_text``) into Markdown.

Asana uses a small set of tags and keeps line breaks as plain newlines.
Unknown tags keep their content, so no text gets lost.
"""

import re
from html.parser import HTMLParser
from typing import List, Optional, Union

from src.export.links import parse_asana_url

_VOID = frozenset({"br", "hr", "img"})
_EMPHASIS = {"strong": "**", "b": "**", "em": "*", "i": "*", "s": "~~", "strike": "~~"}
# Headings must stay below the "## " sections of the exported file
_HEADINGS = {"h1": "###", "h2": "####", "h3": "#####"}


class _Node:
    def __init__(self, tag: str, attrs: Optional[dict] = None) -> None:
        self.tag = tag
        self.attrs = attrs or {}
        self.children: List[Union["_Node", str]] = []


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("root")
        self._stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, dict(attrs))
        self._stack[-1].children.append(node)
        if tag not in _VOID:
            self._stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self._stack[-1].children.append(_Node(tag, dict(attrs)))

    def handle_endtag(self, tag):
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == tag:
                del self._stack[index:]
                return

    def handle_data(self, data):
        self._stack[-1].children.append(data)


def _block(text: str) -> str:
    return f"\n\n{text}\n\n"


def _mention(node: _Node, inner: str, people: bool) -> Optional[str]:
    """Handle Asana @-mentions; ``None`` for an ordinary link."""
    kind = node.attrs.get("data-asana-type")
    if kind == "user" and not people:
        return "Person" if re.search(r"\w@\w", inner) else inner
    gid = node.attrs.get("data-asana-gid")
    href = node.attrs.get("href") or ""
    if kind in ("task", "project") and gid and not people:
        parsed = parse_asana_url(href)
        if parsed != (kind, gid):
            url = f"https://app.asana.com/0/0/{gid}" if kind == "task" else (
                f"https://app.asana.com/0/{gid}/list"
            )
            return _link(inner, url)
    return None


def _render(node: Union[_Node, str], people: bool = True) -> str:
    if isinstance(node, str):
        return node
    tag = node.tag
    if tag in ("ul", "ol"):
        return _block(_render_list(node, people))
    if tag == "table":
        return _block(_render_table(node, people))
    inner = "".join(_render(child, people) for child in node.children)
    if tag in _EMPHASIS:
        return _wrap(inner, _EMPHASIS[tag])
    if tag == "u":
        return f"<u>{inner}</u>" if inner.strip() else inner
    if tag == "a":
        mention = _mention(node, inner, people)
        if mention is not None:
            return mention
        return _link(inner, node.attrs.get("href"))
    if tag in _HEADINGS:
        return _block(f"{_HEADINGS[tag]} {' '.join(inner.split())}")
    if tag == "blockquote":
        return _block("\n".join(f"> {line}".rstrip() for line in inner.strip().split("\n")))
    if tag == "pre":
        return _block(f"```\n{inner.strip(chr(10))}\n```")
    if tag == "code":
        return f"`{inner}`" if inner and "\n" not in inner else inner
    if tag == "br":
        return "\n"
    if tag == "hr":
        return _block("---")
    if tag == "img":
        return "🖼️ (Bild, siehe Anhänge)"
    return inner


def _wrap(text: str, marker: str) -> str:
    """Wrap every line: markers must touch the text and cannot span lines."""
    lines = []
    for line in text.split("\n"):
        core = line.strip()
        if core:
            line = line.replace(core, f"{marker}{core}{marker}", 1)
        lines.append(line)
    return "\n".join(lines)


def _link(text: str, href: Optional[str]) -> str:
    if not href:
        return text
    if not text.strip() or text.strip() == href:
        return href
    label = " ".join(text.split()).replace("[", "(").replace("]", ")")
    return f"[{label}](<{href}>)"


def _render_list(node: _Node, people: bool) -> str:
    lines = []
    number = 0
    for child in node.children:
        if isinstance(child, str):
            if child.strip():
                lines.append(child.strip())
            continue
        if child.tag in ("ul", "ol"):
            lines += [f"    {line}" for line in _render_list(child, people).split("\n")]
            continue
        number += 1
        marker = f"{number}." if node.tag == "ol" else "-"
        text = "".join(_render(c, people) for c in child.children).strip()
        first, *rest = [line for line in text.split("\n") if line.strip()] or [""]
        lines.append(f"{marker} {first}")
        lines += [f"    {line}" for line in rest]
    return "\n".join(lines)


def _render_table(node: _Node, people: bool) -> str:
    rows: List[List[str]] = []

    def collect(current: _Node) -> None:
        for child in current.children:
            if isinstance(child, str):
                continue
            if child.tag == "tr":
                cells = [c for c in child.children if isinstance(c, _Node)]
                rows.append(
                    [" ".join(_render(c, people).split()).replace("|", "\\|") for c in cells]
                )
            else:
                collect(child)

    collect(node)
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    lines = [f"| {' | '.join(row + [''] * (width - len(row)))} |" for row in rows]
    lines.insert(1, "|" + "---|" * width)
    return "\n".join(lines)


def html_to_markdown(html: str, people: bool = True) -> str:
    """Return *html* as Markdown."""
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    text = _render(builder.root, people)
    # At most one empty line, except inside code blocks
    parts = re.split(r"(^```\n.*?^```)", text, flags=re.MULTILINE | re.DOTALL)
    parts[::2] = [re.sub(r"\n[ \t]*(?:\n[ \t]*)+\n", "\n\n", part) for part in parts[::2]]
    return "".join(parts).strip()


def rich_text(html: Optional[str], plain: Optional[str], people: bool = True) -> str:
    """Return the Markdown of *html*, or *plain* if there is no usable HTML."""
    if html:
        converted = html_to_markdown(html, people)
        if converted:
            return converted
    return (plain or "").strip()
