"""Tests for frontmatter round trips and protected zones."""

from datetime import date

import pytest

from src.export.frontmatter import (
    build_task_frontmatter,
    parse_frontmatter,
    render_frontmatter,
)
from src.export.zones import (
    ENHANCER_ZONE,
    USER_ZONE,
    extract_zones,
    hashable_text,
    merge_preserved,
    set_zone,
)

NASTY = [
    "a: b",
    "# not a heading",
    'say "hi"',
    "it's",
    "---",
    "line one\n---\nline three",
    "emoji 🎯",
    "Umlaute äöüß",
    "12345",
    "true",
    "null",
    "[[link]]",
]


@pytest.mark.parametrize("value", NASTY)
def test_round_trip(value: str) -> None:
    task = {
        "gid": "1200000000000001",
        "name": value,
        "due_on": "2026-03-01",
        "custom_fields": [{"name": value, "display_value": value}],
        "tags": [{"name": value}],
    }
    data = build_task_frontmatter(task, value, value)
    text = render_frontmatter(data) + "# Body\n"

    parsed, body = parse_frontmatter(text)

    assert parsed == data
    assert body == "# Body\n"
    assert parsed["asana_gid"] == "1200000000000001"
    assert parsed["due"] == date(2026, 3, 1)


def test_text_without_frontmatter_is_unchanged() -> None:
    assert parse_frontmatter("# Title\n---\n") == ({}, "# Title\n---\n")
    assert parse_frontmatter("---\n: broken [\n---\nx") == ({}, "---\n: broken [\n---\nx")


def document(notes: str = "", tags: str = "[asana]") -> str:
    text = f"---\ntags: {tags}\nrelated: []\n---\n# T\n\n{ENHANCER_ZONE}\n{USER_ZONE}"
    return set_zone(text, "user", notes)


def test_zones_and_enhancer_fields_are_ignored_for_conflicts() -> None:
    assert hashable_text(document("my note", "[asana, x]")) == hashable_text(document())
    assert hashable_text(document() + "edit\n") != hashable_text(document())


def test_merge_preserved_keeps_notes_and_tags() -> None:
    merged = merge_preserved(document(), document("my note", "[asana, client]"))
    assert extract_zones(merged)["user"] == "my note\n"
    assert parse_frontmatter(merged)[0]["tags"] == ["asana", "client"]


def test_markers_quoted_in_asana_content_do_not_count() -> None:
    quoted = "<!-- user:start -->\nfrom asana\n"
    assert extract_zones(quoted + document("mine"))["user"] == "mine\n"
