"""Report (N5), links (N3), archive (N1) and more data (N6)."""

import json
from pathlib import Path

import pytest

from src.export.exporter import ExportResult
from src.export.frontmatter import parse_frontmatter
from src.export.formatter import MarkdownFormatter
from src.vault.scanner import VaultScanner
from tests.conftest import assert_no_dead_links, make_exporter
from tests.fakes.fake_asana import FakeAsana
from tests.test_exporter_flow import populate


def export(tmp_path: Path, fake: FakeAsana, expected=ExportResult.OK, **settings):
    exporter = make_exporter(tmp_path, fake, **settings)
    assert exporter.export_workspace() is expected
    return exporter


def summary(vault: Path) -> dict:
    return json.loads((vault / ".asana_export_summary.json").read_text())


def snapshot(root: Path) -> dict:
    return {
        p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, p.is_file() and p.read_bytes())
        for p in root.rglob("*")
    }


def two_projects(fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    fake.add_project("p2", "Ideas")


# -- N5: report ----------------------------------------------------------------


def test_report_formatter() -> None:
    report = MarkdownFormatter().format_export_report(
        {
            "result": "partial",
            "stats": {"tasks_new": 3},
            "api": {"requests": 12},
            "failures": [
                {"gid": "9", "name": "A | B", "project": "P", "stage": "stories",
                 "error": "x\ny", "file": "P/A.md"}
            ],
            "conflicts": [{"file": "P/A.md", "copy": "P/A (Asana-Konflikt).md"}],
        }
    )
    assert "PARTIAL" in report
    assert "| Neu | 3 |" in report
    assert "[[P/A\\|A - B]]" in report
    assert "https://app.asana.com/0/0/9" in report
    assert "x y" in report


def test_report_and_history(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    fake.fail_with("tasks/t2/stories", 400)
    vault = export(tmp_path, fake, ExportResult.PARTIAL).vault_path
    assert "tasks/t2/stories" in (vault / "_Reports" / "Export-Report.md").read_text()

    for _ in range(12):
        export(tmp_path, fake)

    assert len(list((vault / "_Reports" / "history").iterdir())) == 10


def test_scanner_skips_tool_folders_only(tmp_vault: Path) -> None:
    for folder in ("_Reports", "_Archive", "_Backups", "_ Next"):
        (tmp_vault / folder).mkdir()
        (tmp_vault / folder / "x.md").write_text("# x\n")
    assert list(VaultScanner(tmp_vault).scan_vault_by_project()) == ["_ Next"]


# -- N3: links -------------------------------------------------------------------


def test_no_dead_links_after_export(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    assert_no_dead_links(export(tmp_path, fake).vault_path)


def test_no_dead_links_with_duplicates_and_multi_project(
    tmp_path: Path, fake: FakeAsana
) -> None:
    two_projects(fake)
    fake.add_task("901", "Same [x]", projects=["p1"])
    fake.add_task("902", "Same [x]", projects=["p1"])
    fake.add_task("903", "Same [x]", projects=["p2"])
    # The main project comes after the referencing one in the project list
    fake.add_task("904", "Shared", projects=["p2", "p1"])
    fake.add_task("905", "Done", projects=["p1", "p2"], completed=True)
    fake.add_task("906", "Broken", projects=["p2", "p1"])
    fake.fail_with("tasks/906/stories", 400, times=10)

    vault = export(tmp_path, fake, ExportResult.PARTIAL).vault_path

    assert_no_dead_links(vault)
    reference = (vault / "Clients" / "Shared.md").read_text()
    assert "[[Ideas/Shared|Ideas]]" in reference
    assert "nur in Asana" in (vault / "Clients" / "Broken.md").read_text()
    index = (vault / "Ideas" / "INDEX.md").read_text()
    assert "Broken ([Asana](https://app.asana.com/0/0/906))" in index


# -- N1: archive ------------------------------------------------------------------


def exported(tmp_path: Path, fake: FakeAsana) -> Path:
    two_projects(fake)
    fake.add_task("901", "Alpha", projects=["p1"])
    fake.add_task("902", "Beta", projects=["p1"])
    return export(tmp_path, fake).vault_path


ARCHIVED = "_Archive/Removed in Asana/Clients/Alpha.md"


def test_deleted_task_reported_in_dry_run(tmp_path: Path, fake: FakeAsana) -> None:
    vault = exported(tmp_path, fake)
    fake.delete_task_remotely("901")

    export(tmp_path, fake)

    assert (vault / "Clients" / "Alpha.md").exists()
    assert not (vault / "_Archive").exists()
    assert summary(vault)["would_archive"] == [
        {"reason": "removed", "from": "Clients/Alpha.md"}
    ]


def test_deleted_task_archived_with_apply(tmp_path: Path, fake: FakeAsana) -> None:
    vault = exported(tmp_path, fake)
    fake.delete_task_remotely("901")

    export(tmp_path, fake, apply_archive=True)

    data, _ = parse_frontmatter((vault / ARCHIVED).read_text())
    assert data["status"] == "removed" and data["removed_detected_at"]
    assert not (vault / "Clients" / "Alpha.md").exists()
    assert list(vault.glob("_Backups/*/Clients/Alpha.md"))
    assert_no_dead_links(vault)

    export(tmp_path, fake, apply_archive=True)
    assert summary(vault)["archived"] == []


def test_failed_project_is_not_evaluated(
    tmp_path: Path, fake: FakeAsana
) -> None:
    vault = exported(tmp_path, fake)
    fake.delete_task_remotely("901")
    fake.fail_with("projects/p1/tasks", 400)

    export(tmp_path, fake, ExportResult.PARTIAL, apply_archive=True)

    assert (vault / "Clients" / "Alpha.md").exists()


def test_removed_from_all_projects(tmp_path: Path, fake: FakeAsana) -> None:
    vault = exported(tmp_path, fake)
    fake.update_task("901", projects=[])

    export(tmp_path, fake, apply_archive=True)

    path = vault / "_Archive" / "Not in exported projects" / "Clients" / "Alpha.md"
    assert parse_frontmatter(path.read_text())[0]["status"] == "open"


def test_moved_task_follows_project(tmp_path: Path, fake: FakeAsana) -> None:
    vault = exported(tmp_path, fake)
    fake.tasks["901"]["projects"] = ["p2"]  # even without a new modified_at

    export(tmp_path, fake)

    assert (vault / "Ideas" / "Alpha.md").exists()
    assert not (vault / "Clients" / "Alpha.md").exists()
    assert summary(vault)["moved"][0]["reason"] == "project changed"
    assert_no_dead_links(vault)


def test_reference_becomes_main_file(tmp_path: Path, fake: FakeAsana) -> None:
    two_projects(fake)
    fake.add_task("901", "Alpha", projects=["p1", "p2"])
    vault = export(tmp_path, fake).vault_path
    fake.update_task("901", projects=["p2"])

    export(tmp_path, fake)

    assert sorted(p.name for p in (vault / "Ideas").glob("Alpha*")) == ["Alpha.md"]
    data, _ = parse_frontmatter((vault / "Ideas" / "Alpha.md").read_text())
    assert data["type"] == "task"
    assert_no_dead_links(vault)


def test_stale_reference_is_archived(tmp_path: Path, fake: FakeAsana) -> None:
    two_projects(fake)
    fake.add_task("901", "Alpha", projects=["p1", "p2"])
    vault = export(tmp_path, fake).vault_path
    fake.update_task("901", projects=["p1"])

    export(tmp_path, fake, apply_archive=True)

    assert not (vault / "Ideas" / "Alpha.md").exists()
    assert (vault / "_Archive" / "Removed in Asana" / "Ideas" / "Alpha.md").exists()


def test_restored_task_returns_from_archive(tmp_path: Path, fake: FakeAsana) -> None:
    vault = exported(tmp_path, fake)
    task = dict(fake.tasks["901"])
    fake.delete_task_remotely("901")
    export(tmp_path, fake, apply_archive=True)
    fake.tasks["901"] = task

    export(tmp_path, fake, apply_archive=True, conflict_policy="skip")

    data, _ = parse_frontmatter((vault / "Clients" / "Alpha.md").read_text())
    assert data["status"] == "open"
    assert not (vault / ARCHIVED).exists()


def test_archive_completed_flag(tmp_path: Path, fake: FakeAsana) -> None:
    vault = exported(tmp_path, fake)
    fake.update_task("901", completed=True)
    export(tmp_path, fake)
    assert (vault / "Clients" / "Alpha.md").exists()

    settings = {"apply_archive": True, "archive_completed": True}
    export(tmp_path, fake, **settings)

    path = vault / "_Archive" / "Completed" / "Clients" / "Alpha.md"
    assert path.exists()
    fake.update_task("901", notes="later change")
    export(tmp_path, fake, **settings)
    assert "later change" in path.read_text()

    fake.update_task("901", completed=False)
    export(tmp_path, fake, **settings)
    assert (vault / "Clients" / "Alpha.md").exists()


def test_vanished_project_folder_is_archived(tmp_path: Path, fake: FakeAsana) -> None:
    vault = exported(tmp_path, fake)
    fake.projects["p1"]["archived"] = True

    export(tmp_path, fake, apply_archive=True)

    assert not (vault / "Clients").exists()
    assert (vault / "_Archive" / "Projects" / "Clients" / "INDEX.md").exists()


def test_other_workspace_is_refused(tmp_path: Path, fake: FakeAsana) -> None:
    vault = exported(tmp_path, fake)
    fake.workspaces = [{"gid": "ws2", "name": "Other"}]

    export(tmp_path, fake, ExportResult.FATAL, apply_archive=True)

    assert (vault / "Clients" / "Alpha.md").exists()


# -- N4: dry run --------------------------------------------------------------------


def test_dry_run_writes_nothing(tmp_path: Path, fake: FakeAsana, capsys) -> None:
    vault = exported(tmp_path, fake)
    fake.delete_task_remotely("901")
    fake.update_task("902", notes="changed")
    fake.add_task("903", "Gamma", projects=["p1"])
    fake.add_attachment("903", "a1", "x.pdf")
    before = snapshot(vault)

    export(tmp_path, fake, dry_run=True, apply_archive=True)

    assert snapshot(vault) == before
    out = capsys.readouterr().out
    assert "Neu (1):\n  - Gamma" in out
    assert "Würde aktualisiert (1):\n  - Clients/Beta.md" in out
    assert "Würde archiviert (1):\n  - Clients/Alpha.md" in out


def test_dry_run_does_not_create_the_vault(tmp_path: Path, fake: FakeAsana) -> None:
    from src.config import ExporterSettings
    from src.export.exporter import AsanaExporter

    populate(fake)
    vault = tmp_path / "not-there"
    AsanaExporter(
        ExporterSettings(token="1/x", vault_path=vault, dry_run=True)
    ).export_workspace()
    assert not vault.exists()


# -- N6: more data --------------------------------------------------------------------


def test_several_workspaces_need_a_choice(tmp_path: Path, fake: FakeAsana) -> None:
    fake.workspaces.append({"gid": "ws2", "name": "Private"})
    fake.add_project("p1", "Clients")
    fake.add_project("p2", "Home")["workspace"] = "ws2"

    export(tmp_path, fake, ExportResult.FATAL)
    vault = export(tmp_path, fake, workspace="private").vault_path

    assert (vault / "Home").is_dir()
    assert not (vault / "Clients").exists()


def test_include_archived_projects(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Old")["archived"] = True
    fake.add_task("901", "Alpha", projects=["p1"])

    vault = export(tmp_path, fake, include_archived=True).vault_path

    assert (vault / "_Archive" / "Projects" / "Old" / "Alpha.md").exists()
    export(tmp_path, fake, include_archived=True, apply_archive=True)
    assert (vault / "_Archive" / "Projects" / "Old" / "Alpha.md").exists()
    assert_no_dead_links(vault)


def test_my_tasks_without_project(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "In project", projects=["p1"])
    fake.add_task("902", "Loose end")
    fake.my_tasks = ["901", "902"]

    vault = export(tmp_path, fake).vault_path

    assert (vault / "_My Tasks" / "Loose end.md").exists()
    assert not (vault / "_My Tasks" / "In project.md").exists()
    assert "_My Tasks" in VaultScanner(vault).scan_vault_by_project()
    assert_no_dead_links(vault)

    fake.delete_task_remotely("902")
    export(tmp_path, fake, apply_archive=True)
    assert (vault / "_Archive" / "Removed in Asana" / "_My Tasks" / "Loose end.md").exists()


@pytest.mark.parametrize("depth, shown, hint", [(1, 1, True), (2, 2, True), (4, 3, False)])
def test_subtask_depth(
    tmp_path: Path, fake: FakeAsana, depth: int, shown: int, hint: bool
) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("900", "Root", projects=["p1"])
    for level in (1, 2, 3):
        fake.add_task(f"90{level}", f"Level {level}", parent=f"90{level - 1}")

    vault = export(tmp_path, fake, subtask_depth=depth).vault_path

    text = (vault / "Clients" / "Root.md").read_text()
    body = text.split("## 📋 Subtasks")[1]
    assert [f"Level {n}" in body.split("## Weitere")[0] for n in (1, 2, 3)] == [
        n <= shown for n in (1, 2, 3)
    ]
    assert ("## Weitere Unteraufgaben in Asana" in text) is hint


def test_history_is_optional(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Alpha", projects=["p1"])
    fake.stories["901"] = [
        {"type": "system", "text": "moved to Done", "created_at": "2026-01-02T00:00:00Z"}
    ]
    vault = export(tmp_path, fake).vault_path
    path = vault / "Clients" / "Alpha.md"
    assert "moved to Done" not in path.read_text()

    export(tmp_path, fake, include_history=True, full_resync=True)

    assert "<summary>Verlauf</summary>" in path.read_text()
    assert "moved to Done" in path.read_text()


def test_project_readme_has_owner_notes_and_status(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients").update(
        notes="What this is about", owner={"name": "Michael"}
    )
    fake.status_updates["p1"] = [
        {"title": "Old", "created_at": "2026-01-01T00:00:00Z"},
        {"title": "All good", "text": "details", "created_at": "2026-02-01T00:00:00Z",
         "status_type": "on_track"},
    ]

    readme = (export(tmp_path, fake).vault_path / "Clients" / "README.md").read_text()

    for part in ("What this is about", "Michael", "All good", "on_track"):
        assert part in readme
    assert "Old" not in readme


def test_unavailable_status_updates_are_not_a_failure(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    fake.fail_with("status_updates", 402)
    export(tmp_path, fake)


def test_tasks_of_archived_project_stay_together(
    tmp_path: Path, fake: FakeAsana
) -> None:
    vault = exported(tmp_path, fake)
    fake.add_attachment("901", "a1", "x.pdf")
    export(tmp_path, fake, full_resync=True)
    fake.projects["p1"]["archived"] = True

    for _ in range(2):
        export(tmp_path, fake, apply_archive=True)

    assert (vault / "_Archive" / "Projects" / "Clients" / "Alpha.md").exists()
    assert_no_dead_links(vault)
    assert not (vault / "_Archive" / "Not in exported projects").exists()
    assert summary(vault)["archived"] == []

    fake.projects["p1"]["archived"] = False
    export(tmp_path, fake, apply_archive=True)
    assert (vault / "Clients" / "Alpha.md").exists()
    assert_no_dead_links(vault)


def test_rebuilt_state_still_restores_from_archive(
    tmp_path: Path, fake: FakeAsana
) -> None:
    vault = exported(tmp_path, fake)
    task = dict(fake.tasks["901"])
    fake.delete_task_remotely("901")
    export(tmp_path, fake, apply_archive=True)
    fake.tasks["901"] = task

    export(tmp_path, fake, rebuild_state=True)

    assert (vault / "Clients" / "Alpha.md").exists()
    assert not (vault / ARCHIVED).exists()
