"""A small fake workspace and a digest of its mirror export.

The expected digests were recorded with the code from before the migration mode.
"""

import hashlib
from pathlib import Path
from typing import Dict

# Contain timestamps of the run itself
_VOLATILE = ("_Reports", ".asana_export_state.json", ".asana_export_state.json.bak",
             ".asana_export_summary.json")


def build_workspace(fake) -> None:
    fake.add_project("100", "Alpha")
    fake.add_section("100", "s1", "Doing")
    fake.status_updates["100"] = [
        {"title": "Old", "text": "a", "status_type": "on_track",
         "created_at": "2026-01-01T00:00:00Z"},
        {"title": "New", "text": "b", "status_type": "at_risk",
         "created_at": "2026-02-01T00:00:00Z"},
    ]
    person = {"name": "Tester", "email": "tester@example.com"}
    fake.add_task(
        "1", "First", projects=["100"], due_on="2026-12-15", assignee=person,
        html_notes='<body>See <a href="https://app.asana.com/0/100/2">two</a></body>',
        memberships=[{"project": {"gid": "100"}, "section": {"name": "Doing"}}],
        custom_fields=[{"name": "Prio", "display_value": "High"}],
        tags=[{"name": "Deep Work"}],
        permalink_url="https://app.asana.com/0/100/1",
    )
    fake.add_task("2", "Second", projects=["100"], notes="plain")
    fake.add_task("3", "Sub", parent="1", completed=True,
                  completed_at="2026-01-05T10:00:00Z")
    fake.add_comment("1", "hello")
    fake.add_attachment("1", "900", "pic.png")


def digest(vault: Path) -> Dict[str, str]:
    result = {}
    for path in sorted(vault.rglob("*")):
        relative = path.relative_to(vault).as_posix()
        if path.is_file() and relative.split("/")[0] not in _VOLATILE:
            result[relative] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return result
