"""The exported file is for reading; the complete data lives next to it."""

import json

import yaml

from src.export.frontmatter import parse_frontmatter
from src.export.html_markdown import html_to_markdown, rich_text
from src.export.run import ExportResult
from src.vault.scanner import VaultScanner
from tests.conftest import assert_no_dead_links, make_exporter


def test_asana_rich_text() -> None:
    html = (
        "<body><h1>Plan</h1>Erste Zeile\nzweite <strong>fett </strong>und <em>kursiv</em>"
        "<ul><li>a<ul><li>a1</li></ul></li><li><a href=\"https://x.invalid/(1)\">Link</a></li></ul>"
        "<ol><li>eins</li></ol><a href=\"https://x.invalid\">https://x.invalid</a> 1 &lt; 2</body>"
    )
    assert html_to_markdown(html) == (
        "### Plan\n\nErste Zeile\nzweite **fett** und *kursiv*\n\n"
        "- a\n    - a1\n- [Link](<https://x.invalid/(1)>)\n\n"
        "1. eins\n\nhttps://x.invalid 1 < 2"
    )


def test_rich_text_keeps_unknown_and_unclosed_content() -> None:
    assert html_to_markdown("<body><foo>bleibt</foo> <strong>auch</body>") == "bleibt **auch**"
    assert html_to_markdown("<pre>a\n\n\n\nb</pre>") == "```\na\n\n\n\nb\n```"
    table = "<table><tr><td>a|b</td><td>c</td></tr><tr><td>d</td></tr></table>"
    assert html_to_markdown(table) == "| a\\|b | c |\n|---|---|\n| d |  |"
    assert rich_text("<body></body>", "plain") == "plain"
    assert rich_text(None, None) == ""


def test_task_file_is_compact(tmp_path, fake) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task(
        "1", "Alpha", ["p1"], notes="a b", html_notes="<body><ul><li>a</li><li>b</li></ul></body>"
    )
    fake.add_task("2", "Sub", parent="1", completed=True)
    assert make_exporter(tmp_path, fake).export_workspace() is ExportResult.OK
    vault = tmp_path / "vault"
    text = (vault / "Clients" / "Alpha.md").read_text()

    data, body = parse_frontmatter(text)
    assert all(v not in (None, "", [], {}) for v in data.values())
    assert "## Beschreibung\n\n- a\n- b" in body
    assert "- [x] Sub" in body
    for noise in ("```json", "<body>", "## Metadata", "<details>"):
        assert noise not in text
    assert "> [!info]- Details" in body
    assert "`_Data/1.json`" in body

    raw = json.loads((vault / "_Data" / "1.json").read_text())
    assert raw["task"]["html_notes"].startswith("<body>")
    assert raw["subtasks"]["1"][0]["name"] == "Sub"
    assert_no_dead_links(vault)
    assert "_Data" not in VaultScanner(vault).scan_vault_by_project()


def test_overview_is_created_once(tmp_path, fake) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("1", "Alpha", ["p1"])
    make_exporter(tmp_path, fake).export_workspace()
    path = tmp_path / "vault" / "Übersicht.base"
    views = yaml.safe_load(path.read_text())["views"]
    assert views[0]["name"] == "Offen je Projekt"

    path.write_text("mine")
    make_exporter(tmp_path, fake).export_workspace()
    assert path.read_text() == "mine"


def test_dry_run_writes_neither_data_nor_overview(tmp_path, fake) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("1", "Alpha", ["p1"])
    make_exporter(tmp_path, fake, dry_run=True).export_workspace()
    assert list((tmp_path / "vault").iterdir()) == []
