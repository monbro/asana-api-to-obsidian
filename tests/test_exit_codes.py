"""Each export result maps to its own exit code."""

import json
import sys
from pathlib import Path

import pytest

import asana_obsidian_exporter
from tests.fakes.fake_asana import FakeAsana


def run_main(monkeypatch, vault: Path) -> int:
    # Tests must never read the real .env file
    monkeypatch.setattr(asana_obsidian_exporter, "load_dotenv", lambda: None)
    monkeypatch.setattr(
        sys, "argv", ["exporter", "--token", "1/fake", "--vault", str(vault)]
    )
    with pytest.raises(SystemExit) as exit_info:
        asana_obsidian_exporter.main()
    return exit_info.value.code


@pytest.fixture
def workspace(fake: FakeAsana) -> FakeAsana:
    fake.add_project("p1", "Clients")
    fake.add_task("t1", "Alpha", projects=["p1"])
    return fake


@pytest.mark.parametrize(
    "inject, code, result",
    [
        (lambda f: None, 0, "ok"),
        (lambda f: f.fail_with("tasks/t1", 400), 1, "partial"),
        (lambda f: f.fail_with("users/me", 401), 2, "fatal"),
        (lambda f: f.raise_on("tasks/t1", KeyboardInterrupt), 130, "interrupted"),
    ],
)
def test_exit_code(
    monkeypatch, tmp_path: Path, workspace: FakeAsana, inject, code: int, result: str
) -> None:
    inject(workspace)
    vault = tmp_path / "vault"

    assert run_main(monkeypatch, vault) == code
    data = json.loads((vault / ".asana_export_summary.json").read_text())
    assert data["result"] == result


def test_corrupt_state_exits_with_hint(
    monkeypatch, tmp_path: Path, workspace: FakeAsana, capsys
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / ".asana_export_state.json").write_text("{broken")

    code = run_main(monkeypatch, vault)

    assert code == 2
    assert "--rebuild-state" in capsys.readouterr().err
    assert workspace.requests == []
