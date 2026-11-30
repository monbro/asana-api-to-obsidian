"""The migration mode: Obsidian becomes the new home of the tasks."""

import json
import logging
import shutil
from datetime import date
from pathlib import Path

import pytest
import yaml

from src import cli
from src.export.exporter import ExportResult
from src.export.frontmatter import parse_frontmatter
from src.export.mode import ModeMismatchError
from src.export.state import ExportState
from tests.conftest import assert_no_dead_links, make_exporter
from tests.mirror_snapshot import build_workspace, digest

MIRROR_DIGEST = {
    ".gitignore": "b6ea49f6415f7791",
    "Alpha/First.md": "7058b6e49c3184b6",
    "Alpha/INDEX.md": "c6e1459d63122311",
    "Alpha/README.md": "67e9b1f90d7beffb",
    "Alpha/Second.md": "e1c343a036f0b46b",
    "Alpha/attachments/pic.png": "3a6eb0790f39ac87",
    "_Data/1.json": "91ae4ab63afe19fa",
    "_Data/2.json": "79956489c34ad807",
    "Übersicht.base": "c3d23463256b1e87",
}

OWN = {"name": "Tester", "email": "tester@example.com"}


@pytest.fixture
def project(fake):
    fake.add_project("100", "Alpha")
    fake.add_section("100", "s1", "Doing")
    fake.add_section("100", "s2", "Later")
    return fake


def add(fake, gid, name, section=None, projects=("100",), **fields):
    if section:
        fields["memberships"] = [{"project": {"gid": "100"}, "section": {"name": section}}]
    fields.setdefault("permalink_url", f"https://app.asana.com/0/100/{gid}")
    return fake.add_task(gid, name, projects=list(projects), **fields)


def run(tmp_path, fake, **settings) -> tuple:
    settings.setdefault("mode", "migrate")
    exporter = make_exporter(tmp_path, fake, **settings)
    result = exporter.export_workspace()
    return exporter, result


def vault(tmp_path) -> Path:
    return tmp_path / "vault"


def read(tmp_path, relative) -> str:
    return (vault(tmp_path) / relative).read_text(encoding="utf-8")


def meta(tmp_path, relative) -> dict:
    return parse_frontmatter(read(tmp_path, relative))[0]


def report(tmp_path) -> str:
    return read(tmp_path, "_Reports/Export-Report.md")


# -- phase 1: mode ------------------------------------------------------


def test_mirror_export_is_unchanged(tmp_path, fake):
    build_workspace(fake)
    make_exporter(tmp_path, fake).export_workspace()
    assert digest(vault(tmp_path)) == MIRROR_DIGEST


def test_other_mode_in_a_vault_aborts_without_writing(tmp_path, project, monkeypatch):
    add(project, "1", "First")
    make_exporter(tmp_path, project).export_workspace()
    before = {p: p.read_bytes() for p in vault(tmp_path).rglob("*") if p.is_file()}
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)

    with pytest.raises(SystemExit) as stop:
        cli.main(["export", "--vault", str(vault(tmp_path)), "--token", "1/x",
                  "--mode", "migrate"])

    assert stop.value.code == 2
    assert {p: p.read_bytes() for p in vault(tmp_path).rglob("*") if p.is_file()} == before


def test_mode_from_config_file(tmp_path, project, monkeypatch):
    add(project, "1", "First")
    vault(tmp_path).mkdir()
    (vault(tmp_path) / ".asana2obsidian.toml").write_text('mode = "migrate"\n')
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)

    with pytest.raises(SystemExit) as stop:
        cli.main(["export", "--vault", str(vault(tmp_path)), "--token", "1/x"])

    assert stop.value.code == 0
    assert ExportState(vault(tmp_path)).mode == "migrate"
    assert "migrate" in report(tmp_path)


def test_rebuild_state_keeps_the_mode_of_the_vault(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    run(tmp_path, project, mode=None, rebuild_state=True)
    assert ExportState(vault(tmp_path)).mode == "migrate"


def test_dry_run_shows_mode(tmp_path, project, capsys):
    add(project, "1", "First")
    run(tmp_path, project, dry_run=True)
    assert "migrate" in capsys.readouterr().out
    assert not list(vault(tmp_path).rglob("*"))


def test_local_edit_is_never_overwritten(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    path = vault(tmp_path) / "Alpha/First.md"
    edited = path.read_text(encoding="utf-8").replace("# First", "# My own title")
    path.write_text(edited, encoding="utf-8")
    project.update_task("1", notes="changed in Asana")

    run(tmp_path, project)

    assert path.read_text(encoding="utf-8") == edited
    assert "Alpha/First" in report(tmp_path)
    assert "nicht überschrieben" in report(tmp_path)


def test_edited_tags_count_as_local_edit(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    path = vault(tmp_path) / "Alpha/First.md"
    edited = path.read_text(encoding="utf-8").replace("---\n#", "tags:\n- mine\n---\n#")
    path.write_text(edited, encoding="utf-8")
    project.update_task("1", notes="changed")

    run(tmp_path, project)

    assert path.read_text(encoding="utf-8") == edited


# -- phase 2: calm task files -------------------------------------------


def test_task_file_has_no_asana_ballast(tmp_path, project):
    add(project, "1", "First", due_on="2026-12-15", notes="Text",
        completed=True, completed_at="2026-01-03T10:00:00Z", tags=[{"name": "Deep Work"}])
    project.add_comment("1", "hello")
    project.add_attachment("1", "900", "doc.pdf", b"pdf")
    project.add_attachment("1", "901", "pic.png", b"png")

    run(tmp_path, project, include_completed=True)

    text = read(tmp_path, "Alpha/First.md")
    for ballast in ("<!--", "[!info]", "⏳", "In Asana öffnen", "Eigene Notizen"):
        assert ballast not in text
    assert "> [!quote] 01.01.2026\n> hello" in text
    assert "![[Alpha/attachments/pic.png]]" in text
    assert "[[Alpha/attachments/doc.pdf|doc.pdf]]" in text
    assert "![[Alpha/attachments/doc.pdf" not in text
    data = meta(tmp_path, "Alpha/First.md")
    assert data["asana_gid"] == "1" and data["asana_url"]
    assert data["done"] == date(2026, 1, 3)
    assert data["cover"] == "[[Alpha/attachments/pic.png]]"
    assert data["tags"] == ["Deep-Work"]
    assert "related" not in data and "asana_tags" not in data
    assert_no_dead_links(vault(tmp_path))


def test_moved_file_is_found_by_gid(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    (vault(tmp_path) / "Own").mkdir()
    (vault(tmp_path) / "Alpha/First.md").rename(vault(tmp_path) / "Own/Renamed.md")
    project.update_task("1", notes="new text")

    run(tmp_path, project)

    assert "new text" in read(tmp_path, "Own/Renamed.md")
    assert not (vault(tmp_path) / "Alpha/First.md").exists()


def test_rebuild_state_and_no_overwrite_afterwards(tmp_path, project):
    add(project, "1", "First")
    add(project, "2", "Second")
    run(tmp_path, project)
    path = vault(tmp_path) / "Alpha/First.md"
    edited = path.read_text(encoding="utf-8") + "mine\n"
    path.write_text(edited, encoding="utf-8")
    (vault(tmp_path) / ".asana_export_state.json").unlink()
    (vault(tmp_path) / ".asana_export_state.json.bak").unlink(missing_ok=True)

    exporter, _ = run(tmp_path, project, rebuild_state=True)

    state = ExportState(vault(tmp_path))
    assert {state.get_task_path("1"), state.get_task_path("2")} == {
        "Alpha/First.md", "Alpha/Second.md"}
    assert state.project_folders() == {"100": "Alpha"}
    assert exporter.run_log.stats["tasks_new"] == 0
    project.update_task("1", notes="changed")
    run(tmp_path, project)
    assert path.read_text(encoding="utf-8") == edited


def test_file_without_state_record_is_not_overwritten(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    path = vault(tmp_path) / "Alpha/First.md"
    edited = path.read_text(encoding="utf-8") + "mine\n"
    path.write_text(edited, encoding="utf-8")
    state_file = vault(tmp_path) / ".asana_export_state.json"
    data = json.loads(state_file.read_text())
    data["exported_tasks"] = {}
    state_file.write_text(json.dumps(data))

    run(tmp_path, project)

    assert path.read_text(encoding="utf-8") == edited


# -- phase 3: no people -------------------------------------------------


def _with_people(fake, extra=None):
    other = {"name": "Second Account", "email": "second@example.com"}
    add(fake, "1", "First", assignee=OWN, followers=[other], created_by=OWN,
        completed_by=None,
        html_notes='<body>Ask <a data-asana-type="user" data-asana-gid="5" '
                   'href="https://app.asana.com/0/5/list">@Tester</a></body>',
        custom_fields=[{"name": "Owner", "resource_subtype": "people",
                        "display_value": "Tester",
                        "people_value": [OWN]}])
    add(fake, "2", "Sub", projects=(), parent="1", assignee=extra or OWN,
        completed=True, completed_at="2026-01-01T00:00:00Z", completed_by=OWN)
    fake.stories["1"] = [{"gid": "st", "type": "comment", "text": "hi",
                          "created_at": "2026-01-01T00:00:00Z", "created_by": OWN}]


def _all_text(tmp_path) -> str:
    return "\n".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in vault(tmp_path).rglob("*") if p.is_file()
    )


def test_people_are_left_out(tmp_path, project, caplog):
    _with_people(project)
    with caplog.at_level(logging.DEBUG):
        run(tmp_path, project, own_accounts=("second@example.com",), include_history=True)

    text = read(tmp_path, "Alpha/First.md")
    assert "Tester" not in text.replace("Ask @Tester", "")
    assert "Ask @Tester" in text and "app.asana.com/0/5" not in text
    assert "👤" not in text and "assignee" not in text and "Owner" not in text
    everything = _all_text(tmp_path) + caplog.text
    assert "@example.com" not in everything
    assert "Fremde Personen" not in report(tmp_path)


def test_foreign_person_is_reported(tmp_path, project, caplog):
    _with_people(project, extra={"name": "Stranger", "email": "stranger@example.com"})
    with caplog.at_level(logging.DEBUG):
        run(tmp_path, project, own_accounts=("Second Account",))

    assert "Fremde Personen" in report(tmp_path)
    assert "Stranger" in report(tmp_path)
    assert "Second Account" not in report(tmp_path)
    assert "Stranger" not in read(tmp_path, "Alpha/First.md")
    assert "@example.com" not in _all_text(tmp_path) + caplog.text


# -- phase 4: wikilinks -------------------------------------------------


def test_asana_links_become_wikilinks(tmp_path, project):
    project.add_project("200", "Beta")
    links = [
        '<a href="https://app.asana.com/0/100/2" data-asana-type="task" '
        'data-asana-gid="2">to two</a>',
        '<a href="https://app.asana.com/0/0/2/f">full</a>',
        "https://app.asana.com/1/777/project/100/task/2?focus=true",
        '<a href="https://app.asana.com/0/200/list" data-asana-type="project" '
        'data-asana-gid="200">Beta project</a>',
        '<a href="https://app.asana.com/0/100/999">missing</a>',
    ]
    add(project, "1", "A", html_notes=f"<body>{' and '.join(links)}</body>")
    add(project, "2", "B")
    add(project, "3", "C", projects=("200",))

    run(tmp_path, project, max_workers=1)

    text = parse_frontmatter(read(tmp_path, "Alpha/A.md"))[1]
    assert "[[Alpha/B|to two]]" in text
    assert "[[Alpha/B|full]]" in text
    assert "[[Alpha/B|B]]" in text
    assert "[[Beta/README|Beta project]]" in text
    assert "[missing](<https://app.asana.com/0/100/999>)" in text
    assert meta(tmp_path, "Alpha/A.md")["asana_url"] == "https://app.asana.com/0/100/1"
    assert_no_dead_links(vault(tmp_path))

    exporter, _ = run(tmp_path, project, full_resync=True)
    assert exporter.run_log.stats["tasks_skipped_conflict"] == 0
    assert "[[Alpha/B|to two]]" in read(tmp_path, "Alpha/A.md")


def test_link_to_task_exported_in_a_later_run(tmp_path, project):
    project.add_project("200", "Beta")
    add(project, "1", "A", notes="https://app.asana.com/0/200/3")
    add(project, "3", "C", projects=("200",))
    run(tmp_path, project, project_filter="Alpha")
    assert "https://app.asana.com/0/200/3" in read(tmp_path, "Alpha/A.md")

    run(tmp_path, project)

    assert "[[Beta/C|C]]" in read(tmp_path, "Alpha/A.md")


# -- phase 5: fields and dependencies -----------------------------------


def test_custom_fields_become_properties(tmp_path, project):
    add(project, "1", "First", custom_fields=[
        {"name": "Aufwand Stunden", "resource_subtype": "number", "number_value": 3,
         "display_value": "3"},
        {"name": "Prüf Datum", "resource_subtype": "date",
         "date_value": {"date": "2026-05-01", "date_time": None},
         "display_value": "2026-05-01"},
        {"name": "Themen", "resource_subtype": "multi_enum",
         "multi_enum_values": [{"name": "a"}, {"name": "b"}], "display_value": "a, b"},
        {"name": "Status", "resource_subtype": "enum", "enum_value": {"name": "Gelb"},
         "display_value": "Gelb"},
    ])

    run(tmp_path, project)

    data = meta(tmp_path, "Alpha/First.md")
    assert data["aufwand_stunden"] == 3
    assert data["prüf_datum"] == date(2026, 5, 1)
    assert data["themen"] == ["a", "b"]
    assert data["status"] == "open" and data["feld_status"] == "Gelb"
    assert "custom_fields" not in data
    assert "## Felder" not in read(tmp_path, "Alpha/First.md")


def test_dependencies_become_wikilinks(tmp_path, project):
    add(project, "1", "A", dependencies=[{"gid": "2"}])
    add(project, "2", "B")

    run(tmp_path, project, max_workers=1)

    assert meta(tmp_path, "Alpha/A.md")["blocked_by"] == ["[[Alpha/B|B]]"]
    assert meta(tmp_path, "Alpha/B.md")["blocks"] == ["[[Alpha/A|A]]"]
    assert "blocks" not in meta(tmp_path, "Alpha/A.md")
    assert_no_dead_links(vault(tmp_path))


def test_dependencies_are_not_requested_in_mirror_mode(tmp_path, project):
    add(project, "1", "A", dependencies=[{"gid": "2"}])
    make_exporter(tmp_path, project).export_workspace()
    assert not any("dependencies" in url for _, url in project.requests)


# -- phase 6: notes and tasks -------------------------------------------


def test_note_heuristic(tmp_path, project):
    add(project, "1", "Short", notes="x" * 299)
    add(project, "2", "Long", notes="x" * 300)
    add(project, "3", "Due", notes="x" * 300, due_on="2026-12-01")
    add(project, "4", "Done", notes="x" * 300, completed=True,
        completed_at="2026-01-01T00:00:00Z")
    add(project, "5", "Parent", notes="x" * 300)
    add(project, "6", "Child", projects=(), parent="5")

    run(tmp_path, project, include_completed=True)

    kinds = {n: meta(tmp_path, f"Alpha/{n}.md")["type"]
             for n in ("Short", "Long", "Due", "Done", "Parent")}
    assert kinds == {"Short": "task", "Long": "note", "Due": "task",
                     "Done": "task", "Parent": "task"}
    assert "status" not in meta(tmp_path, "Alpha/Long.md")


def test_project_rules_win_over_heuristic(tmp_path, project):
    project.add_project("200", "Wissen")
    add(project, "1", "Long", notes="x" * 500)
    add(project, "2", "Dated", projects=("200",), due_on="2026-12-01")

    run(tmp_path, project, task_projects=("alpha",), note_projects=("Wissen",))

    assert meta(tmp_path, "Alpha/Long.md")["type"] == "task"
    assert meta(tmp_path, "Wissen/Dated.md")["type"] == "note"


def test_dry_run_lists_classification(tmp_path, project, capsys):
    add(project, "1", "Do it")
    add(project, "2", "Read it", notes="x" * 20)

    run(tmp_path, project, dry_run=True, note_min_chars=10)

    out = capsys.readouterr().out
    assert "Alpha" in out
    assert "Notizen (1): Read it" in out
    assert "Tasks (1): Do it" in out


# -- phase 7: project pages ---------------------------------------------


def test_board_and_readme(tmp_path, project):
    project.status_updates["100"] = [
        {"title": f"Update {i:03d}", "text": "t", "status_type": "on_track",
         "created_at": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}Z",
         "created_by": {"name": "Tester"}}
        for i in range(150)
    ]
    project.projects["100"]["notes"] = "About"
    project.projects["100"]["owner"] = {"name": "Tester"}
    add(project, "1", "First", section="Doing")

    run(tmp_path, project)

    board = yaml.safe_load(read(tmp_path, "Alpha/Board.base"))
    assert board["filters"]["and"] == [
        "file.inFolder(this.file.folder)", 'type == "task"', 'status == "open"']
    kanban = board["views"][0]
    assert kanban["type"] == "kanban"
    assert kanban["groupBy"] == {"property": "note.section", "direction": "ASC"}
    assert kanban["groupOrder"] == [None, "Doing", "Later"]
    assert board["views"][1]["type"] == "table"

    readme = read(tmp_path, "Alpha/README.md")
    assert "About" in readme and "![[Alpha/Board.base]]" in readme
    assert readme.index("Update 149") < readme.index("Update 000")
    assert "Tester" not in readme and "INDEX" not in readme
    assert not (vault(tmp_path) / "Alpha/INDEX.md").exists()

    project.status_updates["100"].append(
        {"title": "Newer", "text": "t", "created_at": "2027-01-01T00:00:00Z"})
    run(tmp_path, project)
    assert read(tmp_path, "Alpha/README.md") == readme


def test_overview_views(tmp_path, project):
    run(tmp_path, project)
    base = yaml.safe_load(read(tmp_path, "Übersicht.base"))
    names = [v["name"] for v in base["views"]]
    for name in ("Heute fällig", "Überfällig", "Nächste 7 Tage", "Ohne Datum",
                 "Erledigt (30 Tage)", "Notizen", "Kürzlich geändert"):
        assert name in names
    assert "tage_ueberfaellig" in base["formulas"]
    assert next(v for v in base["views"] if v["name"] == "Notizen")["type"] == "cards"


def test_reference_stub_is_not_overwritten_after_edit(tmp_path, project):
    project.add_project("200", "Beta")
    add(project, "1", "Both", projects=("100", "200"))
    run(tmp_path, project)
    stub = vault(tmp_path) / "Beta/Both.md"
    assert "⏳" not in stub.read_text(encoding="utf-8")
    edited = stub.read_text(encoding="utf-8") + "mine\n"
    stub.write_text(edited, encoding="utf-8")

    run(tmp_path, project)

    assert stub.read_text(encoding="utf-8") == edited


def test_removed_task_with_local_edit_is_only_moved(tmp_path, project):
    add(project, "1", "Gone")
    run(tmp_path, project)
    path = vault(tmp_path) / "Alpha/Gone.md"
    edited = path.read_text(encoding="utf-8") + "mine\n"
    path.write_text(edited, encoding="utf-8")
    project.delete_task_remotely("1")

    run(tmp_path, project, apply_archive=True)

    moved = vault(tmp_path) / "_Archive/Removed in Asana/Alpha/Gone.md"
    assert moved.read_text(encoding="utf-8") == edited


# -- phase 8: subtasks --------------------------------------------------


def test_subtasks_in_tasks_plugin_format(tmp_path, project):
    add(project, "1", "Parent")
    add(project, "2", "Open", projects=(), parent="1", due_on="2026-12-15",
        start_on="2026-12-01", assignee=OWN, notes="detail")
    add(project, "3", "Closed", projects=(), parent="1", completed=True,
        completed_at="2026-01-01T10:00:00Z")

    run(tmp_path, project)

    text = read(tmp_path, "Alpha/Parent.md")
    assert "- [ ] Open 🛫 2026-12-01 📅 2026-12-15\n    detail" in text
    assert "- [x] Closed ✅ 2026-01-01\n" in text
    assert "Erledigt am" not in text and "↗" not in text


# -- phase 9: start page and enhancer -----------------------------------


def test_start_page_is_created_once(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    start = read(tmp_path, "Start.md")
    assert "![[Übersicht.base#Heute fällig]]" in start
    assert "![[Projekte.base#Aktive Projekte]]" in start
    assert_no_dead_links(vault(tmp_path))

    (vault(tmp_path) / "Start.md").write_text("mine\n", encoding="utf-8")
    run(tmp_path, project)
    assert read(tmp_path, "Start.md") == "mine\n"


def test_enhancer_refuses_a_migration_vault(tmp_path, project, monkeypatch, capsys):
    add(project, "1", "First")
    run(tmp_path, project)
    before = read(tmp_path, "Alpha/First.md")
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)

    with pytest.raises(SystemExit) as stop:
        cli.main(["enhance", "--vault", str(vault(tmp_path))])

    assert stop.value.code == 2
    assert read(tmp_path, "Alpha/First.md") == before


@pytest.mark.parametrize("flags", [["--no-frontmatter"], ["--enhance"]])
def test_options_that_do_not_fit_migrate(tmp_path, monkeypatch, flags):
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)
    with pytest.raises(SystemExit) as stop:
        cli.main(["export", "--vault", str(vault(tmp_path)), "--token", "1/x",
                  "--mode", "migrate", *flags])
    assert stop.value.code == 2
    assert not vault(tmp_path).exists()


# -- edge cases ---------------------------------------------------------


def test_links_follow_a_moved_task(tmp_path, project):
    add(project, "1", "A", notes="https://app.asana.com/0/100/2")
    add(project, "2", "B")
    run(tmp_path, project)
    project.delete_task_remotely("2")

    run(tmp_path, project, apply_archive=True)

    assert "[[_Archive/Removed in Asana/Alpha/B|B]]" in read(tmp_path, "Alpha/A.md")
    assert_no_dead_links(vault(tmp_path))
    exporter, _ = run(tmp_path, project, full_resync=True)
    assert exporter.run_log.stats["tasks_skipped_conflict"] == 0


def test_failed_rebuild_keeps_the_mode(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    project.fail_with("users/me", 401, times=1)

    _, result = run(tmp_path, project, mode=None, rebuild_state=True)

    assert result is ExportResult.FATAL
    assert ExportState(vault(tmp_path)).mode == "migrate"


def test_links_in_code_stay(tmp_path, project):
    add(project, "1", "A",
        notes="    ```\n    https://app.asana.com/0/100/2\n    ```\n`https://app.asana.com/0/100/2`")
    add(project, "2", "B")
    run(tmp_path, project)
    assert "[[Alpha/B" not in read(tmp_path, "Alpha/A.md")


def test_reference_stub_follows_a_renamed_project(tmp_path, project):
    project.add_project("200", "Beta")
    add(project, "1", "Both", projects=("100", "200"))
    run(tmp_path, project)
    project.projects["200"]["archived"] = True
    run(tmp_path, project, include_archived=True)
    project.update_task("1", name="Both", due_on="2026-12-24")

    run(tmp_path, project, include_archived=True)

    assert "2026-12-24" in read(tmp_path, "_Archive/Projects/Beta/Both.md")


def test_mirror_report_does_not_list_skipped_files(tmp_path, project):
    add(project, "1", "First")
    make_exporter(tmp_path, project).export_workspace()
    path = vault(tmp_path) / "Alpha/First.md"
    path.write_text(path.read_text(encoding="utf-8") + "mine\n", encoding="utf-8")
    project.update_task("1", notes="changed")
    make_exporter(tmp_path, project, conflict_policy="skip").export_workspace()
    assert "nicht überschrieben" not in report(tmp_path)


def test_reference_stub_has_no_dependency_links(tmp_path, project):
    project.add_project("200", "Beta")
    add(project, "1", "Both", projects=("100", "200"), dependencies=[{"gid": "2"}])
    add(project, "2", "Other")
    run(tmp_path, project)
    assert "blocked_by" not in read(tmp_path, "Beta/Both.md")


def test_base_files_have_no_yaml_anchors(tmp_path, project):
    run(tmp_path, project)
    for name in ("Übersicht.base", "Alpha/Board.base"):
        assert "&id" not in read(tmp_path, name)


def _empty_by_hand(folder: Path) -> None:
    """What a file manager does that does not show hidden files."""
    for child in folder.iterdir():
        if child.name.startswith("."):
            continue
        shutil.rmtree(child) if child.is_dir() else child.unlink()


@pytest.mark.parametrize("dry_run", [False, True])
def test_emptied_vault_may_change_the_mode(tmp_path, project, monkeypatch, dry_run):
    add(project, "1", "First")
    make_exporter(tmp_path, project).export_workspace()
    make_exporter(tmp_path, project).export_workspace()  # creates the .bak
    (vault(tmp_path) / ".obsidian").mkdir()
    (vault(tmp_path) / ".obsidian/app.json").write_text("{}")
    _empty_by_hand(vault(tmp_path))
    before = {p: p.read_bytes() for p in vault(tmp_path).rglob("*") if p.is_file()}
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)
    flags = ["--dry-run"] if dry_run else []

    with pytest.raises(SystemExit) as stop:
        cli.main(["export", "--vault", str(vault(tmp_path)), "--token", "1/x",
                  "--mode", "migrate", *flags])

    assert stop.value.code == 0
    assert (vault(tmp_path) / ".obsidian/app.json").is_file()
    if dry_run:
        assert {p: p.read_bytes() for p in vault(tmp_path).rglob("*") if p.is_file()} == before
        return
    assert meta(tmp_path, "Alpha/First.md")["type"] == "task"
    assert ExportState(vault(tmp_path)).mode == "migrate"
    backup = vault(tmp_path) / ".asana_export_state.json.bak"
    assert not backup.exists() or json.loads(backup.read_text())["mode"] == "migrate"


def test_emptied_vault_forgets_the_old_state(tmp_path, project):
    add(project, "1", "First")
    project.add_attachment("1", "900", "pic.png")
    run(tmp_path, project)
    _empty_by_hand(vault(tmp_path))

    exporter, _ = run(tmp_path, project)

    assert exporter.run_log.stats["tasks_new"] == 1
    assert (vault(tmp_path) / "Alpha/attachments/pic.png").is_file()


def test_vault_with_any_visible_file_keeps_its_mode(tmp_path, project):
    add(project, "1", "First")
    make_exporter(tmp_path, project).export_workspace()
    _empty_by_hand(vault(tmp_path))
    (vault(tmp_path) / "my note.md").write_text("mine")

    with pytest.raises(ModeMismatchError):
        run(tmp_path, project)
