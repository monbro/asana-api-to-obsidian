"""Regression tests for gaps and data-loss risks found in a code review."""

from pathlib import Path

from src import config
from src.export.run import ExportResult
from tests.conftest import make_exporter


def _read(vault: Path, relative: str) -> str:
    return (vault / relative).read_text(encoding="utf-8")


def _two_projects(fake):
    fake.add_project("p1", "Alpha")
    fake.add_project("p2", "Beta")
    fake.add_section("p1", "s1", "Doing")
    fake.add_section("p2", "s2", "Later")
    fake.add_task(
        "1", "Shared", ["p1", "p2"],
        memberships=[
            {"project": {"gid": "p2"}, "section": {"gid": "s2", "name": "Later"}},
            {"project": {"gid": "p1"}, "section": {"gid": "s1", "name": "Doing"}},
        ],
    )


def test_requested_fields_cover_what_is_rendered() -> None:
    for fields in (config.TASK_OPT_FIELDS, config.SUBTASK_OPT_FIELDS):
        names = set(fields.split(","))
        assert {"custom_fields.name", "custom_fields.display_value"} <= names
        assert "description" not in names  # not a task field
    assert "memberships.project.gid" in config.TASK_OPT_FIELDS.split(",")


def test_section_belongs_to_the_project(tmp_path, fake) -> None:
    _two_projects(fake)
    exporter = make_exporter(tmp_path, fake)
    assert exporter.export_workspace() is ExportResult.OK
    vault = tmp_path / "vault"

    # p2 comes first in "projects" order of the task: its file lives in Alpha
    assert "section: Doing" in _read(vault, "Alpha/Shared.md")
    assert "## 📑 Doing" in _read(vault, "Alpha/INDEX.md")
    assert "section: Later" in _read(vault, "Beta/Shared.md")
    assert "## 📑 Later" in _read(vault, "Beta/INDEX.md")


def test_index_never_drops_a_task_with_unknown_section(tmp_path, fake) -> None:
    fake.add_project("p1", "Alpha")
    fake.add_task("1", "Lost", ["p1"], memberships=[{"section": {"name": "Gone"}}])
    make_exporter(tmp_path, fake).export_workspace()

    assert "Alpha/Lost|Lost" in _read(tmp_path / "vault", "Alpha/INDEX.md")


def test_custom_field_of_any_type_is_shown(tmp_path, fake) -> None:
    fake.add_project("p1", "Alpha")
    field = {"name": "Themen", "display_value": "A, B"}  # multi_enum
    zero = {"name": "Punkte", "number_value": 0, "display_value": "0"}
    fake.add_task("1", "Task", ["p1"], custom_fields=[field, zero])
    fake.add_task("2", "Sub", parent="1", custom_fields=[{"name": "K", "display_value": "v"}])
    make_exporter(tmp_path, fake).export_workspace()

    text = _read(tmp_path / "vault", "Alpha/Task.md")
    assert "- **Themen**: A, B" in text
    assert "- **Punkte**: 0" in text
    assert "- **K**: v" in text


def test_external_attachment_becomes_a_link(tmp_path, fake) -> None:
    fake.add_project("p1", "Alpha")
    fake.add_task("1", "Task", ["p1"])
    fake.add_external_attachment("1", "a1", "Plan", "gdrive", "https://drive.invalid/x(1)")
    exporter = make_exporter(tmp_path, fake)

    assert exporter.export_workspace() is ExportResult.OK
    assert "[Plan](<https://drive.invalid/x(1)>)" in _read(tmp_path / "vault", "Alpha/Task.md")
    assert not any(e.startswith("download/") for e in fake.endpoints())


def test_subtask_comments_are_exported(tmp_path, fake) -> None:
    fake.add_project("p1", "Alpha")
    fake.add_task("1", "Task", ["p1"])
    fake.add_task("2", "Sub", parent="1")
    fake.add_task("3", "Subsub", parent="2")
    fake.add_comment("2", "Notiz zum Subtask\nzweite Zeile")
    fake.add_comment("3", "Notiz ganz unten")
    make_exporter(tmp_path, fake).export_workspace()

    text = _read(tmp_path / "vault", "Alpha/Task.md")
    assert "    > [!quote] Coach · 01.01.2026\n    > Notiz zum Subtask\n    > zweite Zeile" in text
    assert "Notiz ganz unten" in text


def test_subtask_notes_stay_inside_the_item(tmp_path, fake) -> None:
    fake.add_project("p1", "Alpha")
    fake.add_task("1", "Task", ["p1"])
    fake.add_task("2", "Sub", parent="1", notes="eins\n# zwei")
    make_exporter(tmp_path, fake).export_workspace()

    assert "    eins\n    # zwei" in _read(tmp_path / "vault", "Alpha/Task.md")


def test_overwritten_local_edit_is_backed_up(tmp_path, fake) -> None:
    fake.add_project("p1", "Alpha")
    fake.add_task("1", "Task", ["p1"], notes="old")
    vault = tmp_path / "vault"
    make_exporter(tmp_path, fake).export_workspace()
    path = vault / "Alpha" / "Task.md"
    path.write_text(path.read_text(encoding="utf-8").replace("## Beschreibung\n", "## Beschreibung\nmine\n"), encoding="utf-8")

    fake.update_task("1", notes="new")
    make_exporter(tmp_path, fake).export_workspace()

    backups = list(vault.glob("_Backups/*/Alpha/Task.md"))
    assert len(backups) == 1 and "mine" in backups[0].read_text(encoding="utf-8")
    assert "Überschriebene lokale Änderungen" in _read(vault, "_Reports/Export-Report.md")


def test_unedited_update_needs_no_backup(tmp_path, fake) -> None:
    fake.add_project("p1", "Alpha")
    fake.add_task("1", "Task", ["p1"])
    make_exporter(tmp_path, fake).export_workspace()
    fake.update_task("1", notes="new")
    make_exporter(tmp_path, fake).export_workspace()

    assert not (tmp_path / "vault" / "_Backups").exists()


def test_edit_is_backed_up_after_state_rebuild(tmp_path, fake) -> None:
    fake.add_project("p1", "Alpha")
    fake.add_task("1", "Task", ["p1"])
    vault = tmp_path / "vault"
    make_exporter(tmp_path, fake).export_workspace()
    path = vault / "Alpha" / "Task.md"
    path.write_text(path.read_text(encoding="utf-8").replace("> [!info]- Details", "mine\n\n> [!info]- Details"), encoding="utf-8")

    make_exporter(tmp_path, fake, rebuild_state=True).export_workspace()

    backups = list(vault.glob("_Backups/*/Alpha/Task.md"))
    assert len(backups) == 1 and "mine" in backups[0].read_text(encoding="utf-8")


def test_interrupted_write_keeps_the_old_file(tmp_path, monkeypatch) -> None:
    from src.utils import files

    path = tmp_path / "a.md"
    path.write_text("old", encoding="utf-8")

    def fail(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(files.os, "replace", fail)
    try:
        files.atomic_write_text(path, "new")
    except KeyboardInterrupt:
        pass
    assert path.read_text(encoding="utf-8") == "old"
    assert list(tmp_path.iterdir()) == [path]


def test_moved_project_folder_keeps_one_reference_stub(tmp_path, fake) -> None:
    _two_projects(fake)
    vault = tmp_path / "vault"
    make_exporter(tmp_path, fake, include_archived=True).export_workspace()
    fake.projects["p2"]["archived"] = True
    make_exporter(tmp_path, fake, include_archived=True).export_workspace()

    stubs = sorted(p.relative_to(vault).as_posix() for p in vault.rglob("Shared*.md")
                   if "_Backups" not in p.parts)
    assert stubs == ["Alpha/Shared.md", "_Archive/Projects/Beta/Shared.md"]


def test_enhancer_changes_are_no_local_edits(tmp_path, fake) -> None:
    from src.vault.enhancer import VaultEnhancer

    fake.add_project("p1", "Clients")
    fake.add_task("1", "Coaching Methode Reframing", ["p1"], notes="Reframing Gespraech Technik")
    fake.add_task("2", "Coaching Methode Zuhoeren", ["p1"], notes="Reframing Gespraech Technik")
    vault = tmp_path / "vault"
    make_exporter(tmp_path, fake).export_workspace()
    VaultEnhancer(vault).run_all()
    assert "Related Items" in _read(vault, "Clients/Coaching Methode Reframing.md")

    fake.update_task("1", notes="neu")
    make_exporter(tmp_path, fake, full_resync=True).export_workspace()

    assert not (vault / "_Backups").exists()
