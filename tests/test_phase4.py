"""Attachments, conflict copies, gitignore, safe local operations and run lock."""

import json
import os
import sys
from pathlib import Path

import pytest
import requests

import asana_obsidian_exporter
from src.export.exporter import ExportResult
from src.export.lock import LOCK_FILENAME, LockedError, RunLock
from src.utils.logging_config import rotate_logs
from src.vault.cleanup import VaultCleanup
from src.vault.enhancer import VaultEnhancer
from tests.conftest import make_exporter
from tests.fakes.fake_asana import FakeAsana


def export(tmp_path: Path, fake: FakeAsana, expected=ExportResult.OK, **settings):
    exporter = make_exporter(tmp_path, fake, **settings)
    assert exporter.export_workspace() is expected
    return exporter


def with_attachment(fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Alpha", projects=["p1"])
    fake.add_attachment("901", "a1", "notes.pdf", b"%PDF-content")


def snapshot(root: Path) -> dict:
    return {
        p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, p.is_file() and p.read_bytes())
        for p in root.rglob("*")
    }


# -- R6: attachments -------------------------------------------------------------


class BrokenBody:
    def __init__(self) -> None:
        self.reads = 0

    def read(self, size=None):
        self.reads += 1
        if self.reads == 1:
            return b"half"
        raise requests.exceptions.ConnectionError("lost")


def test_broken_download_leaves_no_partial_file(
    tmp_path: Path, fake: FakeAsana, monkeypatch
) -> None:
    with_attachment(fake)
    handle = fake.handle

    def broken(request):
        response = handle(request)
        if "/a1/" in request.url:
            response.raw = BrokenBody()
        return response

    monkeypatch.setattr(fake, "handle", broken)
    vault = export(tmp_path, fake, ExportResult.PARTIAL).vault_path
    assert list((vault / "Clients" / "attachments").iterdir()) == []

    monkeypatch.setattr(fake, "handle", handle)
    export(tmp_path, fake)
    names = [p.name for p in (vault / "Clients" / "attachments").iterdir()]
    assert names == ["notes.pdf"]


def test_wrong_size_is_a_failure(tmp_path: Path, fake: FakeAsana) -> None:
    with_attachment(fake)
    fake.attachments["a1"]["size"] = 999
    vault = export(tmp_path, fake, ExportResult.PARTIAL).vault_path
    assert list((vault / "Clients" / "attachments").iterdir()) == []


def test_shared_attachment_embeds_point_to_existing_file(
    tmp_path: Path, fake: FakeAsana
) -> None:
    with_attachment(fake)
    fake.add_project("p2", "Ideas")
    fake.add_task("902", "Beta", projects=["p2"])
    fake.tasks["902"]["attachments"] = [{"gid": "a1", "name": "notes.pdf"}]

    vault = export(tmp_path, fake).vault_path

    # Which task downloads first, and so owns the folder, depends on the threads
    (stored,) = vault.glob("*/attachments/notes.pdf")
    embed = f"![[{stored.relative_to(vault).as_posix()}]]"
    for path in ("Clients/Alpha.md", "Ideas/Beta.md"):
        assert embed in (vault / path).read_text()
    assert len([u for _, u in fake.requests if "/a1/" in u]) == 1


def test_deleted_attachment_is_downloaded_again(
    tmp_path: Path, fake: FakeAsana
) -> None:
    with_attachment(fake)
    vault = export(tmp_path, fake).vault_path
    target = vault / "Clients" / "attachments" / "notes.pdf"
    target.unlink()

    export(tmp_path, fake, full_resync=True)

    assert target.read_bytes() == b"%PDF-content"


# -- R12: conflict copies ----------------------------------------------------------


def test_copy_policy_keeps_original_tracked(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    fake.add_task("901", "Alpha", projects=["p1"])
    vault = export(tmp_path, fake).vault_path
    original = vault / "Clients" / "Alpha.md"
    original.write_text(original.read_text().replace("# Alpha", "# Alpha (mine)"))

    fake.update_task("901", notes="remote one")
    exporter = export(tmp_path, fake, conflict_policy="copy")
    export(tmp_path, fake, conflict_policy="copy")  # no remote change: no new copy

    [copy] = vault.glob("Clients/Alpha (Asana-Konflikt *).md")
    assert "remote one" in copy.read_text()
    assert "# Alpha (mine)" in original.read_text()
    assert exporter.state.get_task_path("901") == "Clients/Alpha.md"
    data = json.loads((vault / ".asana_export_summary.json").read_text())
    assert data["conflicts"] == []  # the second run had none
    [conflict] = exporter.state.conflicts()
    assert conflict["file"] == "Clients/Alpha.md"
    assert conflict["copy"] == copy.relative_to(vault).as_posix()


# -- R13: gitignore ------------------------------------------------------------------


def test_gitignore_keeps_state_and_itself(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Clients")
    lines = (export(tmp_path, fake).vault_path / ".gitignore").read_text().splitlines()
    assert ".gitignore" not in lines
    assert ".asana_export_state.json" not in lines
    assert {"*.part", ".asana_export.lock", "_Reports/logs/"} <= set(lines)


# -- R14: local file operations --------------------------------------------------------


def client_vault(vault: Path) -> Path:
    clients = vault / "Clients"
    clients.mkdir()
    (clients / "Jane Doe.md").write_text("# Jane Doe\n\n- **Section**: Jane Doe\n")
    (clients / "Agenda_1.md").write_text("# Agenda\n\n- **Section**: Jane Doe\n")
    return clients


@pytest.mark.parametrize(
    "operation",
    [
        lambda v: VaultEnhancer(v).reorganize_client_files(),
        lambda v: VaultCleanup(v).reorganize_by_section(),
        lambda v: VaultCleanup(v).restructure_client_files(),
        lambda v: VaultCleanup(v).move_files([v / "Clients" / "Agenda_1.md"], v / "X"),
        lambda v: VaultCleanup(v).delete_files([v / "Clients" / "Agenda_1.md"]),
    ],
)
def test_dry_run_is_default_and_changes_nothing(tmp_vault: Path, operation) -> None:
    client_vault(tmp_vault)
    before = snapshot(tmp_vault)
    operation(tmp_vault)
    assert snapshot(tmp_vault) == before


@pytest.mark.parametrize(
    "operation",
    [
        lambda v: VaultEnhancer(v).reorganize_client_files(dry_run=False),
        lambda v: VaultCleanup(v).reorganize_by_section(dry_run=False),
        lambda v: VaultCleanup(v).move_files(
            [v / "Clients" / "Agenda_1.md"], v / "X", dry_run=False
        ),
        lambda v: VaultCleanup(v).delete_files(
            [v / "Clients" / "Agenda_1.md"], dry_run=False
        ),
    ],
)
def test_real_run_creates_backup_and_report(tmp_vault: Path, operation) -> None:
    clients = client_vault(tmp_vault)
    content = (clients / "Agenda_1.md").read_text()

    operation(tmp_vault)

    [backup] = tmp_vault.glob("_Backups/*/Clients/Agenda_1.md")
    assert backup.read_text() == content
    [report] = tmp_vault.glob("_Reports/vault-aktionen-*.md")
    assert "Agenda_1.md" in report.read_text()


def test_move_never_overwrites(tmp_vault: Path) -> None:
    clients = client_vault(tmp_vault)
    (tmp_vault / "X").mkdir()
    (tmp_vault / "X" / "Agenda_1.md").write_text("keep me")

    VaultCleanup(tmp_vault).move_files([clients / "Agenda_1.md"], tmp_vault / "X", dry_run=False)

    assert (tmp_vault / "X" / "Agenda_1.md").read_text() == "keep me"
    assert (tmp_vault / "X" / "Agenda_1_1.md").exists()


def test_merge_never_overwrites_its_sources(tmp_vault: Path) -> None:
    clients = client_vault(tmp_vault)  # section name equals a task file name

    VaultCleanup(tmp_vault).reorganize_by_section(dry_run=False)

    assert "# Agenda" in (clients / "Jane Doe_1.md").read_text()


# -- R16: lock and log file -------------------------------------------------------------


def test_active_lock_blocks_second_run(tmp_vault: Path) -> None:
    with RunLock(tmp_vault):
        with pytest.raises(LockedError):
            with RunLock(tmp_vault):
                pass
    assert not (tmp_vault / LOCK_FILENAME).exists()


def test_stale_lock_is_taken_over(tmp_vault: Path, monkeypatch, caplog) -> None:
    (tmp_vault / LOCK_FILENAME).write_text(json.dumps({"pid": 12345}))

    def dead(pid, signal):
        raise ProcessLookupError

    monkeypatch.setattr(os, "kill", dead)
    with RunLock(tmp_vault):
        assert json.loads((tmp_vault / LOCK_FILENAME).read_text())["pid"] == os.getpid()
    assert "stale" in caplog.text


def run_main(monkeypatch, vault: Path):
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)
    monkeypatch.setattr(sys, "argv", ["x", "--token", "1/fake", "--vault", str(vault)])
    with pytest.raises(SystemExit) as exit_info:
        asana_obsidian_exporter.main()
    return exit_info.value.code


def test_main_respects_lock_and_writes_log(
    monkeypatch, tmp_vault: Path, fake: FakeAsana, capsys
) -> None:
    fake.add_project("p1", "Clients")
    with RunLock(tmp_vault):
        assert run_main(monkeypatch, tmp_vault) == 2
    assert fake.requests == []
    assert "läuft bereits" in capsys.readouterr().err

    assert run_main(monkeypatch, tmp_vault) == 0
    [log] = tmp_vault.glob("_Reports/logs/export-*.log")
    assert "Result: OK" in log.read_text()
    assert not (tmp_vault / LOCK_FILENAME).exists()


def test_only_the_newest_logs_are_kept(tmp_path: Path) -> None:
    for i in range(25):
        (tmp_path / f"export-20260101-0000{i:02d}.log").write_text("x")
    rotate_logs(tmp_path, keep=20)
    names = sorted(p.name for p in tmp_path.iterdir())
    assert len(names) == 20 and names[0] == "export-20260101-000005.log"
