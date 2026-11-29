"""CLI (N4), enhancer (N7, N8) and configuration (N9)."""

import hashlib
from pathlib import Path

import pytest

from src import cli
from src.config import ConfigError, VaultConfig, load_vault_config
from src.export.exporter import ExportResult
from src.export.frontmatter import parse_frontmatter
from src.export.zones import extract_zones
from src.vault.cleanup import VaultCleanup
from src.vault.enhancer import VaultEnhancer, jaccard, keywords
from src.vault.scanner import VaultScanner
from tests.conftest import assert_no_dead_links, make_exporter
from tests.fakes.fake_asana import FakeAsana


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch):
    """Tests must never read the real .env file."""
    monkeypatch.setattr("src.cli.load_dotenv", lambda: None)
    for name in ("ASANA_TOKEN", "OBSIDIAN_VAULT_PATH", "VAULT_PATH"):
        monkeypatch.delenv(name, raising=False)


def run_cli(*argv: str) -> int:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(list(argv))
    return exit_info.value.code


def coaching_workspace(fake: FakeAsana) -> None:
    for gid, name in [
        ("p1", "Clients"),
        ("p2", "= Resources 4 Me"),
        ("p3", "_ Next"),
        ("p4", "Methoden Koffer"),
        ("p5", "= Resources 4 Clients"),
    ]:
        fake.add_project(gid, name)
        for i in range(12):
            fake.add_task(
                f"9{gid}{i:02d}", f"{name} item {i}", projects=[gid],
                notes=f"coaching workshop number{i}", due_on="2026-12-01",
            )
    fake.add_task("999", "Shared", projects=["p1", "p3"])


def exported(tmp_path: Path, fake: FakeAsana) -> Path:
    exporter = make_exporter(tmp_path, fake)
    assert exporter.export_workspace() is ExportResult.OK
    return exporter.vault_path


def hashes(root: Path) -> dict:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*") if p.is_file()
    }


# -- N4: command line -----------------------------------------------------------


@pytest.mark.parametrize(
    "argv, expected",
    [
        (["export", "--vault", "v", "--dry-run", "--apply-archive"],
         {"command": "export", "dry_run": True, "apply_archive": True}),
        (["enhance", "--vault", "v", "--apply", "--category", "smart_tagging"],
         {"command": "enhance", "apply": True, "category": "smart_tagging"}),
        (["verify"], {"command": "verify", "vault": None}),
        (["report", "--vault", "v"], {"command": "report", "vault": "v"}),
    ],
)
def test_parsing(argv: list, expected: dict) -> None:
    args = vars(cli.build_parser().parse_args(argv))
    assert expected.items() <= args.items()


@pytest.mark.parametrize(
    "module, command",
    [("asana_obsidian_exporter", "export"), ("enhance_vault", "enhance"),
     ("verify_setup", "verify")],
)
def test_wrappers_call_cli(monkeypatch, module: str, command: str) -> None:
    calls = []
    monkeypatch.setattr("src.cli.main", calls.append)
    monkeypatch.setattr("sys.argv", [module, "--vault", "v"])
    __import__(module).main()
    assert calls == [[command, "--vault", "v"]]


def test_export_enhance_and_report(tmp_path: Path, fake: FakeAsana, capsys) -> None:
    coaching_workspace(fake)
    vault = tmp_path / "vault"

    code = run_cli("export", "--vault", str(vault), "--token", "1/x", "--enhance",
                   "--requests-per-minute", "100000")
    assert code == 0
    assert (vault / "_PERSONAL_DASHBOARD.md").exists()

    capsys.readouterr()
    assert run_cli("report", "--vault", str(vault)) == 0
    assert "# Export-Report" in capsys.readouterr().out


def test_verify_accepts_real_token_shape(
    tmp_path: Path, fake: FakeAsana, capsys
) -> None:
    fake.add_project("p1", "Clients")
    token = "1/1200000000000001:abcdef0123456789"
    assert run_cli("verify", "--token", token, "--vault", str(tmp_path / "v")) == 0
    assert token not in capsys.readouterr().out
    assert {method for method, _ in fake.requests} == {"GET"}


# -- N7: better results ----------------------------------------------------------


def test_similarity() -> None:
    words = keywords("Coaching workshop planning und die Termine")
    assert jaccard(words, words) == 1.0
    assert jaccard(words, keywords("Steuer Erklärung")) == 0.0
    assert keywords("und die für eine with this") == set()


def test_no_time_dependent_tags_and_narrow_context(tmp_vault: Path) -> None:
    (tmp_vault / "Misc").mkdir()
    (tmp_vault / "Misc" / "T.md").write_text(
        "---\ndue: 2020-01-01\n---\n# T\n\n## Notes\nthe client said hello\n"
    )
    [task] = VaultScanner(tmp_vault).scan_vault()
    assert task["context"] == "general"
    assert task["tags"] == []


def test_related_items_are_updated(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Ideas")
    fake.add_task("901", "Garden planning spring", projects=["p1"])
    fake.add_task("902", "Garden planning autumn", projects=["p1"])
    vault = exported(tmp_path, fake)
    VaultEnhancer(vault).run_all()
    path = vault / "Ideas" / "Garden planning spring.md"
    assert parse_frontmatter(path.read_text())[0]["related"] == [
        "[[Ideas/Garden planning autumn]]"
    ]

    other = vault / "Ideas" / "Garden planning autumn.md"
    other.write_text(other.read_text().replace("# Garden planning autumn", "# Taxes"))
    VaultEnhancer(vault).run_all()

    assert parse_frontmatter(path.read_text())[0]["related"] == []
    assert extract_zones(path.read_text())["enhancer"] == ""


def test_dashboard_uses_queries(tmp_path: Path, fake: FakeAsana) -> None:
    coaching_workspace(fake)
    vault = exported(tmp_path, fake)
    VaultEnhancer(vault).run_all()
    dashboard = (vault / "_PERSONAL_DASHBOARD.md").read_text()
    assert "```dataview" in dashboard
    assert "#overdue" not in dashboard and "#priority" not in dashboard


# -- N8: repeatable and safe ------------------------------------------------------


def test_enhancer_idempotent_without_dead_links(
    tmp_path: Path, fake: FakeAsana
) -> None:
    coaching_workspace(fake)
    vault = exported(tmp_path, fake)

    VaultEnhancer(vault).run_all()
    first = hashes(vault)
    VaultEnhancer(vault).run_all()

    assert hashes(vault) == first
    assert_no_dead_links(vault)


def test_enhancer_dry_run_writes_nothing(
    tmp_path: Path, fake: FakeAsana, capsys
) -> None:
    coaching_workspace(fake)
    vault = exported(tmp_path, fake)
    before = sorted(p.as_posix() for p in vault.rglob("*")), hashes(vault)

    assert run_cli("enhance", "--vault", str(vault), "--dry-run") == 0

    assert (sorted(p.as_posix() for p in vault.rglob("*")), hashes(vault)) == before
    out = capsys.readouterr().out
    assert "+++ _PERSONAL_DASHBOARD.md" in out


def test_filled_in_files_are_not_overwritten(
    tmp_path: Path, fake: FakeAsana
) -> None:
    coaching_workspace(fake)
    vault = exported(tmp_path, fake)
    VaultEnhancer(vault).run_all()
    files = [
        vault / "_CLIENT_TEMPLATES" / "01_WELCOME_PACKAGE.md",
        vault / "_CLIENTS_HUB" / "_OUTCOMES_TRACKER.md",
    ]
    for path in files:
        path.write_text("my text")

    VaultEnhancer(vault).run_all()

    assert [p.read_text() for p in files] == ["my text", "my text"]


def test_no_folders_for_missing_projects(tmp_path: Path, fake: FakeAsana) -> None:
    fake.add_project("p1", "Ideas")
    fake.add_task("901", "One", projects=["p1"])
    vault = exported(tmp_path, fake)

    VaultEnhancer(vault).run_all()

    assert not (vault / "= Resources 4 Me").exists()
    assert not (vault / "Methoden Koffer").exists()
    assert_no_dead_links(vault)


# -- N9: configuration -------------------------------------------------------------


def test_defaults_without_file(tmp_vault: Path) -> None:
    assert load_vault_config(tmp_vault) == VaultConfig()


def test_values_from_file(tmp_vault: Path) -> None:
    (tmp_vault / ".asana2obsidian.toml").write_text(
        '[projects]\nclients = ["Kunden"]\n[enhancer]\nrelated_max_items = 2\n'
        '[cleanup]\nguide_whitelist = []\n'
    )
    config = load_vault_config(tmp_vault)
    assert (config.client_projects, config.related_max_items, config.guide_whitelist) == (
        ("Kunden",), 2, (),
    )
    assert VaultCleanup(tmp_vault, config=config).client_project == "Kunden"
    (tmp_vault / "Kunden").mkdir()
    (tmp_vault / "Kunden" / "A.md").write_text("# A\n")
    assert VaultCleanup(tmp_vault, config=config).analyze_project_structure()["total"] == 1


@pytest.mark.parametrize(
    "content",
    [
        "[projects\n",
        "[unknown]\n",
        '[projects]\nclient = ["x"]\n',
        '[projects]\nclients = "Clients"\n',
        "[projects]\nclients = []\n",
        '[enhancer]\nrelated_max_items = "5"\n',
    ],
)
def test_invalid_file(tmp_vault: Path, content: str, capsys) -> None:
    (tmp_vault / ".asana2obsidian.toml").write_text(content)
    with pytest.raises(ConfigError):
        load_vault_config(tmp_vault)
    assert run_cli("enhance", "--vault", str(tmp_vault)) == 2
    assert ".asana2obsidian.toml" in capsys.readouterr().err


def test_example_file_matches_defaults() -> None:
    example = Path(__file__).parent.parent / "docs" / "asana2obsidian.example.toml"
    assert load_vault_config(Path("."), example) == VaultConfig()
