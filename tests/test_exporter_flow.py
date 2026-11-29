"""End-to-end exporter runs against the fake Asana API."""

import json
from pathlib import Path

import pytest

from src.api.client import AsanaApiError
from src.export.exporter import ExportResult
from src.export.frontmatter import parse_frontmatter
from src.export.zones import extract_zones
from src.vault.enhancer import VaultEnhancer
from tests.conftest import make_exporter
from tests.fakes.fake_asana import FakeAsana


def populate(fake: FakeAsana) -> None:
    """2 projects, 5 tasks, 1 subtask, 1 comment, 1 attachment."""
    fake.add_project("p1", "Clients")
    fake.add_project("p2", "Ideas")
    for gid, name, project in [
        ("t1", "Alpha", "p1"),
        ("t2", "Beta", "p1"),
        ("t3", "Gamma", "p1"),
        ("t4", "Delta", "p2"),
        ("t5", "Epsilon", "p2"),
    ]:
        fake.add_task(gid, name, projects=[project])
    fake.add_task("s1", "Alpha child", parent="t1")
    fake.add_comment("t1", "Hello from a comment")
    fake.add_attachment("t1", "a1", "notes.pdf", b"%PDF-fake")


def task_files(vault: Path) -> list:
    return sorted(
        p.relative_to(vault).as_posix()
        for p in vault.rglob("*.md")
        if p.name not in ("INDEX.md", "README.md")
    )


def summary(vault: Path) -> dict:
    return json.loads((vault / ".asana_export_summary.json").read_text())


def test_single_run_exports_all_tasks(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    exporter = make_exporter(tmp_path, fake)

    assert exporter.export_workspace() is ExportResult.OK

    vault = exporter.vault_path
    assert task_files(vault) == [
        "Clients/Alpha.md",
        "Clients/Beta.md",
        "Clients/Gamma.md",
        "Ideas/Delta.md",
        "Ideas/Epsilon.md",
    ]
    alpha = (vault / "Clients" / "Alpha.md").read_text(encoding="utf-8")
    assert "Alpha child" in alpha
    assert "Hello from a comment" in alpha
    assert (vault / "Clients" / "attachments" / "notes.pdf").read_bytes() == b"%PDF-fake"
    assert {method for method, _ in fake.requests} <= {"GET", "HEAD"}


# -- R5: errors are propagated ------------------------------------------------


def test_pagination_failure_marks_project_failed(
    tmp_path: Path, fake: FakeAsana, monkeypatch
) -> None:
    populate(fake)
    monkeypatch.setattr("src.api.client.PAGE_SIZE_MAX", 2)
    exporter = make_exporter(tmp_path, fake)
    vault = exporter.vault_path
    (vault / "Clients").mkdir()
    (vault / "Clients" / "INDEX.md").write_text("old index")
    fake.fail_on_page("projects/p1/tasks", 2)

    assert exporter.export_workspace() is ExportResult.PARTIAL

    assert (vault / "Clients" / "INDEX.md").read_text() == "old index"
    assert not (vault / "Clients" / "README.md").exists()
    assert (vault / "Ideas" / "Delta.md").exists()
    failures = summary(vault)["failures"]
    assert [(f["gid"], f["stage"]) for f in failures] == [("p1", "project")]


def test_project_list_failure_aborts_run(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    fake.fail_with("projects", 400)
    exporter = make_exporter(tmp_path, fake)

    assert exporter.export_workspace() is ExportResult.FATAL
    assert task_files(exporter.vault_path) == []


def test_task_detail_404_returns_none(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    api = make_exporter(tmp_path, fake).api
    assert api.get_task_details("missing") is None

    fake.fail_with("tasks/t1", 400)
    with pytest.raises(AsanaApiError):
        api.get_task_details("t1")


def test_failed_task_is_reported_and_not_recorded(
    tmp_path: Path, fake: FakeAsana
) -> None:
    populate(fake)
    fake.fail_with("tasks/t2/stories", 400)
    exporter = make_exporter(tmp_path, fake)

    assert exporter.export_workspace() is ExportResult.PARTIAL

    assert not exporter.state.is_task_exported("t2")
    [failure] = summary(exporter.vault_path)["failures"]
    assert (failure["gid"], failure["name"], failure["project"], failure["stage"]) == (
        "t2",
        "Beta",
        "Clients",
        "stories",
    )


def test_failed_attachment_is_retried_next_run(
    tmp_path: Path, fake: FakeAsana
) -> None:
    populate(fake)
    fake.fail_with("download/a1/*", 404)
    first = make_exporter(tmp_path, fake)

    assert first.export_workspace() is ExportResult.PARTIAL
    assert (first.vault_path / "Clients" / "Alpha.md").exists()
    assert summary(first.vault_path)["failures"][0]["stage"] == "attachment"

    second = make_exporter(tmp_path, fake)
    assert second.export_workspace() is ExportResult.OK
    assert (second.vault_path / "Clients" / "attachments" / "notes.pdf").exists()
    assert "notes.pdf" in (second.vault_path / "Clients" / "Alpha.md").read_text()
    assert len(task_files(second.vault_path)) == 5


# -- R4: retries ---------------------------------------------------------------


def test_export_survives_429_bursts(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    fake.fail_every(3, 429, headers={"Retry-After": "1"})
    exporter = make_exporter(tmp_path, fake)

    assert exporter.export_workspace() is ExportResult.OK

    assert len(task_files(exporter.vault_path)) == 5
    api = summary(exporter.vault_path)["api"]
    assert api["rate_limited"] > 0
    assert api["retries"] == api["rate_limited"]
    assert api["requests"] == len(fake.requests)


def test_export_survives_503_and_timeouts(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    fake.fail_with("projects/p1/tasks", 503, times=2)
    fake.raise_timeout("tasks/t2", times=2)
    fake.fail_with("download/a1/*", 502)
    exporter = make_exporter(tmp_path, fake)

    assert exporter.export_workspace() is ExportResult.OK
    assert len(task_files(exporter.vault_path)) == 5


def test_401_aborts_run(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    fake.fail_with("tasks/*", 401, times=100)
    exporter = make_exporter(tmp_path, fake, max_workers=1)

    assert exporter.export_workspace() is ExportResult.FATAL
    # No retries and no second project after an authentication failure
    assert "projects/p2/tasks" not in fake.endpoints()


def test_403_from_file_storage_does_not_abort_run(
    tmp_path: Path, fake: FakeAsana
) -> None:
    populate(fake)
    fake.fail_with("download/a1/*", 403)
    exporter = make_exporter(tmp_path, fake)

    assert exporter.export_workspace() is ExportResult.PARTIAL
    assert len(task_files(exporter.vault_path)) == 5


# -- R1: state survives interruption -------------------------------------------


def test_interrupted_run_then_rerun_creates_no_duplicates(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    for i in range(10):
        fake.add_task(f"t{i}", f"Task {i}", projects=["p1"])
    fake.raise_on("tasks/t3", KeyboardInterrupt)
    first = make_exporter(tmp_path, fake, max_workers=1)

    assert first.export_workspace() is ExportResult.INTERRUPTED
    assert summary(first.vault_path)["result"] == "interrupted"

    second = make_exporter(tmp_path, fake, max_workers=1)
    assert second.export_workspace() is ExportResult.OK

    files = task_files(second.vault_path)
    assert files == [f"Clients/Task {i}.md" for i in range(10)]


# -- R9: parallel writes -------------------------------------------------------


def test_parallel_same_name_tasks_get_distinct_files(
    tmp_path: Path, fake: FakeAsana
) -> None:
    fake.add_project("p1", "Clients")
    for i in range(20):
        fake.add_task(f"90{i}", "Same", projects=["p1"])
    exporter = make_exporter(tmp_path, fake, max_workers=8)

    assert exporter.export_workspace() is ExportResult.OK

    files = task_files(exporter.vault_path)
    assert len(files) == 20
    for i in range(20):
        path = exporter.vault_path / exporter.state.get_task_path(f"90{i}")
        assert f"- **Asana ID**: `90{i}`" in path.read_text()


@pytest.mark.parametrize("name", ["INDEX", "readme", "", "..."])
def test_task_name_cannot_collide_with_project_files(
    tmp_path: Path, fake: FakeAsana, name: str
) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", name, projects=["p1"])
    exporter = make_exporter(tmp_path, fake)

    assert exporter.export_workspace() is ExportResult.OK

    path = exporter.vault_path / exporter.state.get_task_path("901")
    assert path.name.lower() not in ("index.md", "readme.md", ".md")
    assert "- **Asana ID**: `901`" in path.read_text()


# -- R2: relative paths and lookup by GID --------------------------------------


def export(tmp_path: Path, fake: FakeAsana, **settings):
    exporter = make_exporter(tmp_path, fake, **settings)
    assert exporter.export_workspace() is ExportResult.OK
    return exporter


def test_state_paths_are_relative(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    exporter = export(tmp_path, fake)
    assert exporter.state.get_task_path("t1") == "Clients/Alpha.md"


def test_moved_file_is_updated_in_place(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    vault = export(tmp_path, fake).vault_path
    target = vault / "Clients" / "Sorted" / "My Alpha.md"
    target.parent.mkdir()
    (vault / "Clients" / "Alpha.md").rename(target)

    fake.update_task("t1", notes="changed remotely")
    exporter = export(tmp_path, fake)

    assert "changed remotely" in target.read_text()
    assert not (vault / "Clients" / "Alpha.md").exists()
    assert exporter.state.get_task_path("t1") == "Clients/Sorted/My Alpha.md"


def test_deleted_file_is_recreated(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    vault = export(tmp_path, fake).vault_path
    (vault / "Clients" / "Beta.md").unlink()

    export(tmp_path, fake)

    assert (vault / "Clients" / "Beta.md").exists()


def test_rebuild_state_from_vault(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    fake.add_task("t6", "Shared", projects=["p1", "p2"])
    vault = export(tmp_path, fake).vault_path
    before = task_files(vault)
    (vault / "Clients" / "Alpha.md").rename(vault / "Clients" / "Renamed.md")
    (vault / ".asana_export_state.json").write_text("{broken")
    (vault / ".asana_export_state.json.bak").write_text("{broken")

    exporter = export(tmp_path, fake, rebuild_state=True)

    assert task_files(vault) == sorted(set(before) - {"Clients/Alpha.md"} | {"Clients/Renamed.md"})
    assert exporter.state.get_task_path("t1") == "Clients/Renamed.md"
    assert exporter.state.get_task_path("t6") == "Clients/Shared.md"
    assert exporter.state.get_reference_path("t6", "p2") == "Ideas/Shared.md"


# -- R3: reference files ---------------------------------------------------------


def test_reference_file_stable_across_runs(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    fake.add_project("p2", "Ideas")
    fake.add_project("p3", "Later")
    fake.add_task("901", "Shared", projects=["p1", "p2", "p3"])

    for _ in range(3):
        exporter = export(tmp_path, fake)

    assert task_files(exporter.vault_path) == [
        "Clients/Shared.md",
        "Ideas/Shared.md",
        "Later/Shared.md",
    ]
    reference = (exporter.vault_path / "Ideas" / "Shared.md").read_text()
    data, _ = parse_frontmatter(reference)
    assert (data["asana_gid"], data["asana_project_gid"], data["type"]) == (
        "901", "p2", "reference",
    )


# -- R11a: unchanged tasks cost no detail requests ------------------------------


def test_second_run_without_changes_only_lists(
    tmp_path: Path, fake: FakeAsana
) -> None:
    populate(fake)
    export(tmp_path, fake)
    fake.requests.clear()

    export(tmp_path, fake)

    assert not [e for e in fake.endpoints() if e.startswith("tasks/")]


def test_full_resync_rewrites_in_place(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    vault = export(tmp_path, fake).vault_path
    (vault / "Clients" / "Beta.md").write_text("local edit")
    fake.requests.clear()

    export(tmp_path, fake, full_resync=True)

    assert "tasks/t2" in fake.endpoints()
    assert "# Beta" in (vault / "Clients" / "Beta.md").read_text()
    assert len(task_files(vault)) == 5


# -- R7: completed tasks ---------------------------------------------------------


def test_completed_after_export_is_updated(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    vault = export(tmp_path, fake).vault_path
    fake.update_task("t1", completed=True, completed_at="2026-01-02T00:00:00.000Z")

    export(tmp_path, fake)

    assert "✅ **Done**" in (vault / "Clients" / "Alpha.md").read_text()


# -- R10 / N2: zones and frontmatter -------------------------------------------


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def add_note(path: Path, note: str) -> None:
    edit(path, "<!-- user:start -->\n", f"<!-- user:start -->\n{note}\n")


def related_tasks(fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Coaching workshop planning", projects=["p1"])
    fake.add_task("902", "Coaching workshop followup", projects=["p1"])
    for i in range(10):
        fake.add_task(f"91{i}", f"Filler {i}", projects=["p1"])


def test_frontmatter_is_written(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    vault = export(tmp_path, fake).vault_path

    data, body = parse_frontmatter((vault / "Clients" / "Alpha.md").read_text())

    assert (data["asana_gid"], data["type"], data["status"], data["project"]) == (
        "t1", "task", "open", "Clients",
    )
    assert data["tags"] == ["asana"]
    assert body.startswith("# Alpha")


def test_no_frontmatter_option(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    vault = export(tmp_path, fake, frontmatter=False).vault_path
    assert (vault / "Clients" / "Alpha.md").read_text().startswith("# Alpha")


@pytest.mark.parametrize("with_frontmatter", [True, False])
def test_enhance_then_export_keeps_zones(
    tmp_path: Path, fake: FakeAsana, monkeypatch, with_frontmatter: bool
) -> None:
    # Similarity scoring is improved in plan 03/N7; here only the writing counts
    monkeypatch.setattr(
        VaultEnhancer,
        "_find_related_items",
        lambda self, task, min_similarity: [
            t for t in self.tasks
            if t["title"].startswith("Coaching") and t["path"] != task["path"]
        ],
    )
    related_tasks(fake)
    settings = {"conflict_policy": "copy", "frontmatter": with_frontmatter}
    vault = export(tmp_path, fake, **settings).vault_path
    path = vault / "Clients" / "Coaching workshop planning.md"
    add_note(path, "my own note")

    enhancer = VaultEnhancer(vault)
    enhancer.load()
    enhancer.implement_smart_tagging()
    enhancer.implement_relationship_graph()
    enhancer.improve_project_navigation()
    enhanced = extract_zones(path.read_text())["enhancer"]
    tags = parse_frontmatter(path.read_text())[0]["tags"]
    index_zone = extract_zones((vault / "Clients" / "INDEX.md").read_text())["enhancer"]
    assert "Coaching workshop followup" in enhanced
    assert "client" in tags
    assert index_zone

    fake.update_task("901", notes="changed remotely")
    exporter = export(tmp_path, fake, **settings)

    text = path.read_text()
    assert "changed remotely" in text
    assert extract_zones(text) == {"enhancer": enhanced, "user": "my own note\n"}
    assert parse_frontmatter(text)[0]["tags"] == tags
    assert extract_zones((vault / "Clients" / "INDEX.md").read_text())["enhancer"] == index_zone
    assert not list(vault.rglob("*_CONFLICT_*"))
    assert exporter._stats["tasks_skipped_conflict"] == 0


def test_user_note_survives_reexport(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    vault = export(tmp_path, fake).vault_path
    add_note(vault / "Clients" / "Beta.md", "remember this")

    fake.update_task("t2", notes="new")
    export(tmp_path, fake)
    export(tmp_path, fake, full_resync=True)

    assert "remember this" in (vault / "Clients" / "Beta.md").read_text()


def test_edit_outside_zones_is_conflict(tmp_path: Path, fake: FakeAsana) -> None:
    populate(fake)
    vault = export(tmp_path, fake).vault_path
    path = vault / "Clients" / "Beta.md"
    edit(path, "# Beta", "# Beta (my edit)")

    fake.update_task("t2", notes="new")
    exporter = export(tmp_path, fake, conflict_policy="skip")

    assert "# Beta (my edit)" in path.read_text()
    assert exporter._stats["tasks_skipped_conflict"] == 1


def test_enhancer_tags_on_reference_survive(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Ideas")
    fake.add_project("p2", "Clients")
    fake.add_task("901", "Shared", projects=["p1", "p2"])
    vault = export(tmp_path, fake).vault_path
    enhancer = VaultEnhancer(vault)
    enhancer.load()
    enhancer.implement_smart_tagging()
    reference = vault / "Clients" / "Shared.md"
    enhanced = reference.read_text()
    assert "client" in parse_frontmatter(enhanced)[0]["tags"]

    export(tmp_path, fake)

    assert reference.read_text() == enhanced
