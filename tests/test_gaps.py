"""Data gaps found while reviewing plan 02."""

from pathlib import Path

from src.export.exporter import ExportResult
from tests.conftest import make_exporter
from tests.fakes.fake_asana import FakeAsana


def export(tmp_path: Path, fake: FakeAsana, expected=ExportResult.OK, **settings):
    exporter = make_exporter(tmp_path, fake, **settings)
    assert exporter.export_workspace() is expected
    return exporter


def all_text(vault: Path) -> str:
    return "\n".join(p.read_text() for p in vault.rglob("*.md"))


def test_projects_with_the_same_name_get_separate_folders(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    fake.add_project("p2", "Clients")
    fake.add_task("901", "One", projects=["p1"])
    fake.add_task("902", "Two", projects=["p2"])

    for _ in range(2):
        vault = export(tmp_path, fake).vault_path

    assert "One" in (vault / "Clients" / "INDEX.md").read_text()
    assert "Two" in (vault / "Clients_1" / "INDEX.md").read_text()
    assert (vault / "Clients_1" / "Two.md").exists()


def test_reserved_and_empty_project_names(tmp_path: Path, fake: FakeAsana) -> None:
    for gid, name in [("p1", "_Archive"), ("p2", "..."), ("p3", ".hidden")]:
        fake.add_project(gid, name)
        fake.add_task(f"9{gid}", f"Task {gid}", projects=[gid])

    vault = export(tmp_path, fake).vault_path

    assert not list(vault.glob("*.md"))
    assert (vault / "_Archive_1" / "Task p1.md").exists()
    assert not (vault / "_Archive").exists()


def test_task_whose_first_project_is_not_exported(
    tmp_path: Path, fake: FakeAsana, monkeypatch
) -> None:
    fake.add_project("p1", "Old")
    fake.add_project("p2", "Current")
    fake.add_task("901", "Important", projects=["p1", "p2"], notes="the content")
    listed = fake._route

    def hide_p1(endpoint, query):  # like an archived project
        status, body = listed(endpoint, query)
        if endpoint == "projects":
            body["data"] = [p for p in body["data"] if p["gid"] != "p1"]
        return status, body

    monkeypatch.setattr(fake, "_route", hide_p1)

    vault = export(tmp_path, fake).vault_path

    assert "the content" in (vault / "Current" / "Important.md").read_text()


def test_subtask_in_a_project_without_its_parent(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("900", "Parent elsewhere")
    fake.add_task("901", "Orphan work", projects=["p1"], parent="900")

    vault = export(tmp_path, fake).vault_path

    assert (vault / "Clients" / "Orphan work.md").exists()


def test_filenames_are_safe_for_links_and_file_system(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Fix [bug] #12 ^x\nsecond line", projects=["p1"])
    fake.add_task("902", "ü" * 400, projects=["p1"])

    vault = export(tmp_path, fake).vault_path

    for path in (vault / "Clients").glob("*.md"):
        assert not set(path.stem) & set("[]#^|\n")
        assert len(path.name.encode()) <= 255
    assert len(list((vault / "Clients").glob("*.md"))) == 4


def test_forbidden_single_resource_does_not_abort_run(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Private")
    fake.add_project("p2", "Open")
    fake.add_task("901", "Visible", projects=["p2"])
    fake.fail_with("projects/p1/tasks", 403)

    vault = export(tmp_path, fake, ExportResult.PARTIAL).vault_path

    assert (vault / "Open" / "Visible.md").exists()


def test_rebuild_state_does_not_duplicate_attachments(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Alpha", projects=["p1"])
    fake.add_attachment("901", "a1", "notes.pdf", b"%PDF-content")
    export(tmp_path, fake)

    vault = export(tmp_path, fake, rebuild_state=True).vault_path

    names = [p.name for p in (vault / "Clients" / "attachments").iterdir()]
    assert names == ["notes.pdf"]


def test_attachments_of_tasks_and_subtasks_are_listed_separately(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Alpha", projects=["p1"])
    fake.add_task("902", "Child", parent="901")
    fake.add_attachment("901", "a1", "one.pdf", b"1")
    fake.add_attachment("902", "a2", "two.pdf", b"22")

    vault = export(tmp_path, fake).vault_path

    text = (vault / "Clients" / "Alpha.md").read_text()
    assert "![[Clients/attachments/one.pdf]]" in text
    assert "![[Clients/attachments/two.pdf]]" in text
    assert "- **Attachments**: 1" in text


def test_failed_attachment_listing_is_reported_and_retried(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Alpha", projects=["p1"])
    fake.add_attachment("901", "a1", "one.pdf", b"1")
    fake.fail_with("attachments", 403)

    vault = export(tmp_path, fake, ExportResult.PARTIAL).vault_path
    assert (vault / "Clients" / "Alpha.md").exists()

    export(tmp_path, fake)
    assert (vault / "Clients" / "attachments" / "one.pdf").exists()


def test_system_story_for_attachment_is_kept(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Alpha", projects=["p1"])
    fake.stories["901"] = [
        {"type": "system", "resource_subtype": "attachment_added",
         "text": "attached contract.pdf", "created_at": "2026-01-02T00:00:00Z"},
        {"type": "system", "resource_subtype": "marked_complete",
         "text": "completed this task", "created_at": "2026-01-03T00:00:00Z"},
    ]

    text = (export(tmp_path, fake).vault_path / "Clients" / "Alpha.md").read_text()

    timeline = text.split("## Timeline / Comments")[1]
    assert "contract.pdf" in timeline
    assert "completed this task" not in text
