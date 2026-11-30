"""Plan 05: the migration mode, extended."""

import tomllib
from datetime import date, timedelta

import pytest
import yaml

from src import cli
from src.config import ConfigError, load_vault_config
from src.export.frontmatter import parse_frontmatter
from tests.conftest import assert_no_dead_links, make_exporter
from tests.test_migrate_mode import add, meta, project, read, report, run, vault  # noqa: F401


def base(tmp_path, relative):
    return yaml.safe_load(read(tmp_path, relative))


def view(data, name):
    return next(v for v in data["views"] if v["name"] == name)


def view_names(data):
    return [v["name"] for v in data["views"]]


# -- phase 1: board and overview follow the data ------------------------


def test_board_shows_dates_only_if_a_task_has_them(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    order = base(tmp_path, "Alpha/Board.base")["views"][0]["order"]
    assert order == ["file.name"]


def test_board_shows_dates_and_tags(tmp_path, project):
    add(project, "1", "First", due_on="2026-12-01", start_on="2026-11-01",
        tags=[{"name": "x"}])
    run(tmp_path, project)
    order = base(tmp_path, "Alpha/Board.base")["views"][0]["order"]
    assert order == ["file.name", "due", "start", "tags"]


@pytest.mark.parametrize("name", ["(no section)", "Untitled section", ""])
def test_default_section_is_no_section(tmp_path, project, name):
    project.add_section("100", "s0", name)
    add(project, "1", "First", section=name or None,
        memberships=[{"project": {"gid": "100"}, "section": {"name": name}}])
    run(tmp_path, project)

    assert "section" not in meta(tmp_path, "Alpha/First.md")
    board = base(tmp_path, "Alpha/Board.base")
    assert board["views"][0]["groupOrder"] == [None, "Doing", "Later"]
    assert 'type == "task"' in board["filters"]["and"]
    assert 'status == "open"' in board["filters"]["and"]


def test_overview_starts_with_open_per_project(tmp_path, project):
    run(tmp_path, project)
    data = base(tmp_path, "Übersicht.base")
    assert view_names(data)[0] == "Offen je Projekt"
    assert view(data, "Offen je Abschnitt")["groupBy"]["property"] == "note.section"
    old = view(data, "Lange nicht angefasst")["filters"]["and"]
    assert any('today() - "1y"' in f for f in old)


# -- phase 3: sections on hold ------------------------------------------

HOLD = "= on Hold"


@pytest.fixture
def on_hold(project):
    project.add_section("100", "s9", HOLD)
    project.add_section("100", "s10", "@ToRemember & Hold")
    project.sections["100"].insert(0, project.sections["100"].pop(-2))  # first
    add(project, "1", "Parked", section=HOLD)
    return project


def _filters(data, name):
    return " ".join(str(f) for f in view(data, name)["filters"]["and"])


def test_without_hold_sections_nothing_is_on_hold(tmp_path, on_hold):
    run(tmp_path, on_hold)
    data = base(tmp_path, "Übersicht.base")
    assert "Zurückgestellt" not in view_names(data)
    assert "contains(section)" not in read(tmp_path, "Übersicht.base")
    order = base(tmp_path, "Alpha/Board.base")["views"][0]["groupOrder"]
    assert order[1] == HOLD


def test_hold_sections_are_filtered(tmp_path, on_hold):
    run(tmp_path, on_hold, hold_sections=(HOLD,))
    data = base(tmp_path, "Übersicht.base")
    listed = f'["{HOLD}"].contains(section)'
    for name in ("Offen je Projekt", "Offen je Abschnitt", "Lange nicht angefasst"):
        assert f"!{listed}" in view(data, name)["filters"]["and"]
    assert listed in view(data, "Zurückgestellt")["filters"]["and"]
    assert view(data, "Zurückgestellt")["groupBy"]["property"] == "file.folder"
    assert "contains" not in _filters(data, "Überfällig")

    order = base(tmp_path, "Alpha/Board.base")["views"][0]["groupOrder"]
    assert order == [None, "Doing", "Later", "@ToRemember & Hold", HOLD]

    data = meta(tmp_path, "Alpha/Parked.md")
    assert data["status"] == "open" and data["section"] == HOLD
    assert "hold" not in " ".join(data)
    assert "&id" not in read(tmp_path, "Übersicht.base")


def test_dry_run_offers_a_toml_block(tmp_path, on_hold, capsys):
    on_hold.add_section("100", "s11", 'Say "later"')
    run(tmp_path, on_hold, dry_run=True)
    out = capsys.readouterr().out

    block = out[out.index("[umzug]"):out.index("]\n", out.index("hold_sections = [") + 18) + 2]
    assert tomllib.loads(block) == {"umzug": {"hold_sections": []}}
    assert "# Alpha" in block
    assert '# "@ToRemember & Hold",  # Vorschlag' in block
    assert '# "Doing",\n' in block
    assert block.index("@ToRemember") < block.index('"Doing"')
    uncommented = block.replace('  # "', '  "')
    assert 'Say "later"' in tomllib.loads(uncommented)["umzug"]["hold_sections"]


def test_unknown_hold_section_is_reported(tmp_path, on_hold):
    run(tmp_path, on_hold, hold_sections=(HOLD, "on Hodl"))
    text = report(tmp_path)
    assert "on Hodl" in text and "in keinem Projekt" in text
    assert f"- {HOLD}" not in text


def test_hold_sections_from_config(tmp_path):
    vault(tmp_path).mkdir()
    config = vault(tmp_path) / ".asana2obsidian.toml"
    config.write_text('[umzug]\nhold_sections = ["= on Hold"]\n', encoding="utf-8")
    assert load_vault_config(vault(tmp_path)).hold_sections == (HOLD,)
    config.write_text("[umzug]\nhold_sections = [\n]\n", encoding="utf-8")
    assert load_vault_config(vault(tmp_path)).hold_sections == ()
    config.write_text('[umzug]\nhold_sections = "x"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_vault_config(vault(tmp_path))


# -- phase 2: more on the card ------------------------------------------

JOB = "https://example.org/job"


@pytest.mark.parametrize("notes, expected", [
    (f"{JOB}\n\nmaybe?", JOB),
    (f"- {JOB}.", JOB),
    (f"Stelle: {JOB}", JOB),  # essentially a link
    (f"{JOB} https://example.org/other", JOB),
    ("https://en.wikipedia.org/wiki/A_(b) read", "https://en.wikipedia.org/wiki/A_(b)"),
    ("nothing here", None),
    ("https://app.asana.com/0/100/2", None),
    (f"https://app.asana.com/0/100/2 {JOB}", JOB),
    (f"A long text about something else entirely, where {JOB} is only a side note.", None),
])
def test_link_property(tmp_path, project, notes, expected):
    add(project, "1", "First", notes=notes)
    run(tmp_path, project)
    assert meta(tmp_path, "Alpha/First.md").get("link") == expected
    order = base(tmp_path, "Alpha/Board.base")["views"][0]["order"]
    assert ("link" in order) is bool(expected)


def test_link_from_rich_text(tmp_path, project):
    add(project, "1", "First", html_notes=f'<body><a href="{JOB}">the job</a></body>')
    run(tmp_path, project)
    assert meta(tmp_path, "Alpha/First.md")["link"] == JOB


def test_subtask_count(tmp_path, project):
    add(project, "1", "Parent")
    add(project, "2", "A", projects=(), parent="1")
    for gid in ("3", "4"):
        add(project, gid, gid, projects=(), parent="1", completed=True,
            completed_at="2026-01-01T00:00:00Z")
    add(project, "5", "Single")

    run(tmp_path, project)

    assert meta(tmp_path, "Alpha/Parent.md")["subtasks"] == "1/3"
    assert "subtasks" not in meta(tmp_path, "Alpha/Single.md")
    assert "subtasks" in base(tmp_path, "Alpha/Board.base")["views"][0]["order"]
    assert "summary" not in meta(tmp_path, "Alpha/Parent.md")


# -- phase 7: is everything there? --------------------------------------


def status_of(tmp_path):
    text = report(tmp_path)
    return text[text.index("## Umzugsstand"):]


def part(text, heading):
    start = text.index(f"### {heading}")
    end = text.find("\n###", start + 4)
    return text[start:end if end > 0 else len(text)]


def _done_and_archived(fake):
    add(fake, "1", "Done", completed=True, completed_at="2026-01-01T00:00:00Z")
    fake.add_project("200", "Old")
    fake.projects["200"]["archived"] = True
    add(fake, "2", "Archived task", projects=("200",))


def test_migration_takes_completed_and_archived(tmp_path, project):
    _done_and_archived(project)
    run(tmp_path, project)
    assert meta(tmp_path, "Alpha/Done.md")["status"] == "completed"
    assert (vault(tmp_path) / "_Archive/Projects/Old/Archived task.md").is_file()
    text = status_of(tmp_path)
    assert "**vollständig**" in text
    assert "Tasks in Asana: 2" in text and "im Vault: 2" in text


def test_mirror_does_not_take_completed(tmp_path, project):
    _done_and_archived(project)
    make_exporter(tmp_path, project).export_workspace()
    assert not (vault(tmp_path) / "Alpha/Done.md").exists()
    assert not (vault(tmp_path) / "_Archive").exists()
    assert "Umzugsstand" not in report(tmp_path)


@pytest.mark.parametrize("flags, completed, archived", [
    ([], None, None),
    (["--no-completed", "--no-archived"], False, False),
    (["--include-completed", "--include-archived"], True, True),
])
def test_cli_switches(tmp_path, monkeypatch, flags, completed, archived):
    seen = []
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)
    monkeypatch.setattr(
        "src.cli._run_export",
        lambda s: seen.append(s) or cli.ExportResult.OK,
    )
    with pytest.raises(SystemExit):
        cli.main(["export", "--vault", str(vault(tmp_path)), "--token", "1/x",
                  "--mode", "migrate", "--dry-run", *flags])
    assert (seen[0].include_completed, seen[0].include_archived) == (completed, archived)


def test_filtered_tasks_are_missing(tmp_path, project):
    _done_and_archived(project)
    run(tmp_path, project, include_completed=False, include_archived=False)
    text = status_of(tmp_path)
    assert "**unvollständig**" in text
    assert "Done" in part(text, "Fehlt") and "gefiltert" in part(text, "Fehlt")
    assert "--no-archived" in text


def test_failed_task_is_missing(tmp_path, project):
    add(project, "1", "Broken")
    add(project, "2", "Fine")
    project.fail_with("tasks/1", 400, times=1)
    run(tmp_path, project)
    text = status_of(tmp_path)
    assert "**unvollständig**" in text
    assert "Broken" in part(text, "Fehlt") and "Fine" not in part(text, "Fehlt")
    assert "Tasks in Asana: 2" in text and "im Vault: 1" in text


def test_failed_project_is_named(tmp_path, project):
    add(project, "1", "First")
    project.fail_with("projects/100/tasks", 400, times=1)
    run(tmp_path, project)
    text = status_of(tmp_path)
    assert "**unvollständig**" in text and "Alpha" in text


def test_attachments_are_counted_in_later_runs(tmp_path, project):
    add(project, "1", "First")
    project.add_attachment("1", "900", "pic.png")
    project.add_external_attachment("1", "901", "Doc", "gdrive", "https://drive.invalid/x")
    run(tmp_path, project)
    run(tmp_path, project)
    text = part(status_of(tmp_path), "Anhänge")
    assert "heruntergeladen: 1" in text
    assert "nur verlinkt: 1" in text
    assert "fehlgeschlagen: 0" in text


def test_failed_attachment_is_incomplete(tmp_path, project):
    add(project, "1", "First")
    project.add_attachment("1", "900", "pic.png")
    project.fail_with("download/900/*", 404, times=1)
    run(tmp_path, project)
    text = status_of(tmp_path)
    assert "**unvollständig**" in text
    assert "fehlgeschlagen: 1" in text


def test_remaining_asana_links_are_listed(tmp_path, project):
    project.add_project("200", "Beta")
    add(project, "1", "A", notes="https://app.asana.com/0/200/3",
        dependencies=[{"gid": "999"}])
    add(project, "3", "C", projects=("200",))
    add(project, "4", "Clean")
    run(tmp_path, project, project_filter="Alpha")
    text = part(status_of(tmp_path), "Verbleibende Asana-Links")
    assert "[[Alpha/A\\|A]]" in text and "| 2 |" in text
    assert "Clean" not in text
    assert "nur Projekt" in status_of(tmp_path)
    assert_no_dead_links(vault(tmp_path))


def test_locally_edited_files_are_listed(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    path = vault(tmp_path) / "Alpha/First.md"
    path.write_text(path.read_text(encoding="utf-8") + "mine\n", encoding="utf-8")
    project.update_task("1", notes="changed")
    run(tmp_path, project)
    assert "[[Alpha/First" in part(status_of(tmp_path), "Lokal bearbeitet")


def test_report_command_shows_only_the_status(tmp_path, project, monkeypatch, capsys):
    add(project, "1", "First")
    run(tmp_path, project)
    capsys.readouterr()
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)
    with pytest.raises(SystemExit) as stop:
        cli.main(["report", "--vault", str(vault(tmp_path)), "--umzug"])
    out = capsys.readouterr().out
    assert stop.value.code == 0
    assert out.startswith("## Umzugsstand") and "## Zähler" not in out


def test_aborted_run_does_not_claim_completeness(tmp_path, project):
    add(project, "1", "First")
    project.fail_with("users/me", 401, times=1)
    run(tmp_path, project)
    assert "nicht ermittelt" in status_of(tmp_path)


# -- phase 8: new entries in Obsidian -----------------------------------

TEMPLATE = "_Vorlagen/Task.md"


def test_task_template_is_created_once(tmp_path, project):
    run(tmp_path, project)
    data = meta(tmp_path, TEMPLATE)
    assert data["type"] == "task" and data["status"] == "open" and "project" in data
    (vault(tmp_path) / TEMPLATE).write_text("mine\n", encoding="utf-8")
    run(tmp_path, project)
    assert read(tmp_path, TEMPLATE) == "mine\n"


def test_template_is_not_a_task_of_the_overview(tmp_path, project):
    run(tmp_path, project)
    assert '!file.inFolder("_Vorlagen")' in base(tmp_path, "Übersicht.base")["filters"]["and"]


def test_project_may_not_take_the_template_folder(tmp_path, project):
    project.add_project("300", "_Vorlagen")
    add(project, "1", "X", projects=("300",))
    run(tmp_path, project)
    assert (vault(tmp_path) / "_Vorlagen_1/X.md").is_file()


def test_mirror_has_no_template(tmp_path, project):
    make_exporter(tmp_path, project).export_workspace()
    assert not (vault(tmp_path) / "_Vorlagen").exists()


# -- phase 5: project pages ---------------------------------------------


def _ago(days):
    return f"{date.today() - timedelta(days=days)}T00:00:00.000Z"


def test_project_status(tmp_path, project):
    project.projects["100"]["modified_at"] = _ago(10)
    project.add_project("200", "Quiet")["modified_at"] = _ago(800)
    project.add_project("300", "Gone")["archived"] = True
    project.add_project("400", "Busy tasks")["modified_at"] = _ago(800)
    project.add_project("500", "No date")
    add(project, "1", "Old", projects=("500",))
    project.tasks["1"]["modified_at"] = _ago(800)
    add(project, "2", "New", projects=("400",))
    project.tasks["2"]["modified_at"] = _ago(3)

    run(tmp_path, project)

    def status(folder):
        return meta(tmp_path, f"{folder}/README.md")["projekt_status"]

    assert status("Alpha") == "active"
    assert status("Quiet") == "someday"
    assert status("_Archive/Projects/Gone") == "archived"
    assert status("Busy tasks") == "active"
    assert status("No date") == "someday"


def test_project_page_lists_sections(tmp_path, on_hold):
    add(on_hold, "2", "Do", section="Doing")
    add(on_hold, "3", "Inbox")
    add(on_hold, "4", "Done", section="Doing", completed=True,
        completed_at="2026-01-01T00:00:00Z")

    run(tmp_path, on_hold, hold_sections=(HOLD,))

    data = meta(tmp_path, "Alpha/README.md")
    assert data["offene_tasks"] == 3 and data["abschnitte"] == 4
    readme = read(tmp_path, "Alpha/README.md")
    listing = readme[readme.index("## Abschnitte"):readme.index("## Board")]
    assert listing.split("\n")[2:7] == [
        f"- {HOLD}: 1 (zurückgestellt)", "- Doing: 1", "- Later: 0",
        "- @ToRemember & Hold: 0", "- ohne Abschnitt: 1",
    ]


def test_start_page_embeds_the_projects(tmp_path, project):
    run(tmp_path, project)
    start = read(tmp_path, "Start.md")
    assert "![[Projekte.base#Aktive Projekte]]" in start
    assert "[[Alpha/README" not in start
    data = base(tmp_path, "Projekte.base")
    assert data["filters"]["and"] == ['type == "project"']
    assert view_names(data) == ["Aktive Projekte", "Alle Projekte"]
    assert view(data, "Aktive Projekte")["type"] == "cards"
    assert view(data, "Aktive Projekte")["filters"]["and"] == ['projekt_status == "active"']
    assert view(data, "Alle Projekte")["type"] == "table"
    assert "&id" not in read(tmp_path, "Projekte.base")
    assert_no_dead_links(vault(tmp_path))


# -- phase 6: readable filenames ----------------------------------------


@pytest.mark.parametrize("name, filename", [
    ("Liste bewerben?", "Liste bewerben"),
    ("Los jetzt!?", "Los jetzt"),
    ("beworben: Jobs", "beworben - Jobs"),
    ("Jobs / Stellen \\ A|B", "Jobs - Stellen - A-B"),
    ('Das "Beste" <neu>', "Das 'Beste' (neu)"),
    ("Was?  Wie #1 _", "Was Wie _1"),
    ("???", "untitled"),
])
def test_readable_filenames(tmp_path, project, name, filename):
    add(project, "1", name)
    run(tmp_path, project)
    assert (vault(tmp_path) / f"Alpha/{filename}.md").is_file()


def test_long_name_is_cut_and_kept_as_alias(tmp_path, project):
    name = "Hostessjobs: Messehostessen für Leipzig (m/w/d) – " + "sehr gut bezahlt " * 5
    name = name.strip()
    add(project, "1", name)
    add(project, "2", name)

    run(tmp_path, project)

    files = sorted(p.stem for p in (vault(tmp_path) / "Alpha").glob("Host*.md"))
    assert len(files) == 2 and files[1] == f"{files[0]}_1"
    assert len(files[0]) <= 80 and not files[0].endswith(" ")
    assert name.replace(":", " -").replace("/", "-").startswith(files[0] + " ")
    data, body = parse_frontmatter(read(tmp_path, f"Alpha/{files[0]}.md"))
    assert data["aliases"] == [name]
    assert body.startswith(f"# {name}\n")


def test_short_name_has_no_alias(tmp_path, project):
    add(project, "1", "Short?")
    run(tmp_path, project)
    assert "aliases" not in meta(tmp_path, "Alpha/Short.md")


def test_existing_files_are_not_renamed(tmp_path, project):
    add(project, "1", "First")
    run(tmp_path, project)
    project.update_task("1", name="Other?")
    run(tmp_path, project)
    assert (vault(tmp_path) / "Alpha/First.md").is_file()
    assert not (vault(tmp_path) / "Alpha/Other.md").exists()


def test_mirror_filenames_stay(tmp_path, project):
    add(project, "1", "Liste bewerben?")
    make_exporter(tmp_path, project).export_workspace()
    assert (vault(tmp_path) / "Alpha/Liste bewerben_.md").is_file()


def test_overview_groups_by_folder_not_by_property(tmp_path, on_hold):
    """A card made with "+ New" has an empty "project", but lies in the folder."""
    run(tmp_path, on_hold, hold_sections=(HOLD,))
    data = base(tmp_path, "Übersicht.base")
    for name in ("Offen je Projekt", "Zurückgestellt"):
        assert view(data, name)["groupBy"]["property"] == "file.folder"
