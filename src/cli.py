"""
Command line interface: ``python3 -m src.cli <command>``.

Commands: ``export``, ``enhance``, ``verify``, ``report``.  The scripts in the
project root are thin wrappers around these commands.

Environment variables (also read from ``.env``):
    ASANA_TOKEN           Personal Access Token (alternative to --token).
    OBSIDIAN_VAULT_PATH   Default vault path (alternative to --vault).
"""

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv

from src.config import (
    RATE_LIMIT_REQUESTS_PER_MINUTE,
    SUBTASK_FETCH_DEPTH,
    ConfigError,
    ExporterSettings,
    load_vault_config,
)
from src.export import migration_status
from src.export.exporter import AsanaExporter, ExportResult
from src.export.lock import LockedError, RunLock
from src.export.mode import (
    MIGRATE,
    MODES,
    ExportProfile,
    ModeMismatchError,
    resolve_mode,
)
from src.export.state import StateCorruptError, stored_mode
from src.utils.logging_config import close_log_file, configure_logging, rotate_logs
from src.vault.enhancer import ALL_CATEGORIES, CLIENT_CATEGORIES, VaultEnhancer
from src.verify import run_checks

EXIT_CODES = {
    ExportResult.OK: 0,
    ExportResult.PARTIAL: 1,
    ExportResult.FATAL: 2,
    ExportResult.INTERRUPTED: 130,
}

DEFAULT_ENHANCE_VAULT = "./obsidian-asana-import"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m src.cli",
        description="Export Asana (read-only) into an Obsidian vault.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    env_vault = os.getenv("OBSIDIAN_VAULT_PATH")

    def vault_option(command, default=env_vault) -> None:
        command.add_argument(
            "--vault",
            default=default,
            required=not default,
            help="Path to the Obsidian vault directory.",
        )

    def config_option(command) -> None:
        command.add_argument(
            "--config",
            type=Path,
            help="Vault configuration (default: <vault>/.asana2obsidian.toml).",
        )

    export = commands.add_parser("export", help="Export from Asana (read-only).")
    vault_option(export)
    config_option(export)
    export.add_argument("--token", help="Asana token (or ASANA_TOKEN).")
    export.add_argument("--debug", action="store_true", help="Debug logging.")
    export.add_argument("--project", help="Only the project with this name.")
    export.add_argument("--workspace", help="Workspace name or GID.")
    export.add_argument(
        "--mode",
        choices=MODES,
        help="mirror: copy of Asana (default). migrate: Obsidian becomes the new "
        "home; the files are yours.",
    )
    export.add_argument(
        "--conflict-policy",
        choices=["overwrite", "skip", "copy"],
        help="What to do with locally edited files (default: overwrite, "
        "in migrate mode: skip).",
    )
    def switch(name: str, include_help: str) -> None:
        # None: the default of the mode
        group = export.add_mutually_exclusive_group()
        group.add_argument(
            f"--include-{name}", action="store_true", default=None, help=include_help
        )
        group.add_argument(
            f"--no-{name}",
            dest=f"include_{name}",
            action="store_false",
            help=f"Leave {name} out (migrate mode includes them by default).",
        )

    switch("completed", "Include completed tasks.")
    export.add_argument(
        "--completed-days",
        type=int,
        help="Include tasks completed within the last N days.",
    )
    switch("archived", "Include archived projects.")
    export.add_argument(
        "--include-history", action="store_true", help="Add system stories."
    )
    export.add_argument(
        "--subtask-depth",
        type=int,
        default=SUBTASK_FETCH_DEPTH,
        help=f"Subtask levels to embed (default: {SUBTASK_FETCH_DEPTH}).",
    )
    export.add_argument("--max-workers", type=int, default=4)
    export.add_argument(
        "--requests-per-minute", type=int, default=RATE_LIMIT_REQUESTS_PER_MINUTE
    )
    export.add_argument(
        "--no-frontmatter", action="store_true", help="No YAML in task files."
    )
    export.add_argument(
        "--dry-run", action="store_true", help="Only show what would change."
    )
    export.add_argument(
        "--full-resync", action="store_true", help="Rewrite all tasks in place."
    )
    export.add_argument(
        "--rebuild-state",
        action="store_true",
        help="Rebuild the state file from the files in the vault.",
    )
    export.add_argument(
        "--apply-archive",
        action="store_true",
        help="Move files of removed tasks into _Archive/ (otherwise only listed).",
    )
    export.add_argument(
        "--archive-completed",
        action="store_true",
        help="Also archive completed tasks (needs --apply-archive).",
    )
    export.add_argument(
        "--enhance", action="store_true", help="Run the enhancer afterwards."
    )

    enhance = commands.add_parser("enhance", help="Enhance the exported vault.")
    vault_option(enhance, env_vault or os.getenv("VAULT_PATH") or DEFAULT_ENHANCE_VAULT)
    config_option(enhance)
    enhance.add_argument("--category", choices=ALL_CATEGORIES)
    enhance.add_argument("--client-categories", action="store_true")
    enhance.add_argument("--debug", action="store_true")
    mode = enhance.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true", help="Show changes, write nothing."
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Also really move files (client_file_reorganization).",
    )

    verify = commands.add_parser("verify", help="Check setup and API access.")
    verify.add_argument("--vault", default=env_vault)
    verify.add_argument("--token", help="Asana token (or ASANA_TOKEN).")

    report = commands.add_parser("report", help="Print the last export report.")
    vault_option(report)
    report.add_argument(
        "--umzug",
        action="store_true",
        help="Only show whether everything has arrived (migrate mode).",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> None:
    """Parse *argv* and exit with the command's exit code."""
    load_dotenv()
    args = build_parser().parse_args(argv)
    handler = {
        "export": _export,
        "enhance": _enhance,
        "verify": _verify,
        "report": _report,
    }[args.command]
    try:
        sys.exit(handler(args))
    except ConfigError as exc:
        print(f"Konfigurationsfehler: {exc}", file=sys.stderr)
        sys.exit(2)


def _export(args: argparse.Namespace) -> int:
    token = args.token or os.getenv("ASANA_TOKEN")
    if not token:
        print(
            "Asana token required. Set the ASANA_TOKEN environment variable "
            "or pass --token.",
            file=sys.stderr,
        )
        return EXIT_CODES[ExportResult.FATAL]
    vault = Path(args.vault)
    # Fail on a broken configuration before anything is exported
    config = load_vault_config(vault, args.config)
    stored = stored_mode(vault)
    try:
        mode = resolve_mode(args.mode or config.mode, stored, args.rebuild_state)
    except ModeMismatchError as exc:
        print(f"Falscher Modus für dieses Vault: {exc}", file=sys.stderr)
        return EXIT_CODES[ExportResult.FATAL]
    if not ExportProfile.for_mode(mode).zones:
        for flag, given in (("--no-frontmatter", args.no_frontmatter), ("--enhance", args.enhance)):
            if given:
                print(f"{flag} geht nicht mit --mode {MIGRATE}.", file=sys.stderr)
                return EXIT_CODES[ExportResult.FATAL]
    settings = ExporterSettings(
        token=token,
        mode=mode,
        own_accounts=config.own_accounts,
        note_projects=config.note_projects,
        task_projects=config.task_projects,
        note_min_chars=config.note_min_chars,
        hold_sections=config.hold_sections,
        vault_path=vault,
        debug=args.debug,
        project_filter=args.project,
        workspace=args.workspace,
        conflict_policy=args.conflict_policy,
        include_completed=args.include_completed,
        completed_within_days=args.completed_days,
        include_archived=args.include_archived,
        include_history=args.include_history,
        subtask_depth=args.subtask_depth,
        max_workers=args.max_workers,
        requests_per_minute=args.requests_per_minute,
        frontmatter=not args.no_frontmatter,
        dry_run=args.dry_run,
        full_resync=args.full_resync,
        rebuild_state=args.rebuild_state,
        apply_archive=args.apply_archive,
        archive_completed=args.archive_completed,
    )

    if settings.dry_run:  # no lock, no log file: nothing may be written
        configure_logging(logging.DEBUG if args.debug else logging.INFO)
        return EXIT_CODES[_run_export(settings)]

    vault.mkdir(parents=True, exist_ok=True)
    try:
        with RunLock(vault):
            log_folder = vault / "_Reports" / "logs"
            handler = configure_logging(
                logging.DEBUG if args.debug else logging.INFO,
                log_file=log_folder / f"export-{datetime.now():%Y%m%d-%H%M%S}.log",
            )
            try:
                rotate_logs(log_folder)
                result = _run_export(settings)
                if args.enhance and result in (ExportResult.OK, ExportResult.PARTIAL):
                    VaultEnhancer(vault, config=config).run_all()
                return EXIT_CODES[result]
            finally:
                close_log_file(handler)
    except LockedError as exc:
        print(f"Ein anderer Export läuft bereits. {exc}", file=sys.stderr)
        return EXIT_CODES[ExportResult.FATAL]


def _run_export(settings: ExporterSettings) -> ExportResult:
    try:
        exporter = AsanaExporter(settings)
    except StateCorruptError as exc:
        logging.error("%s", exc)
        print(
            "State-Datei beschädigt. Mit --rebuild-state neu aufbauen.",
            file=sys.stderr,
        )
        return ExportResult.FATAL
    return exporter.export_workspace()


def _enhance(args: argparse.Namespace) -> int:
    configure_logging(logging.DEBUG if args.debug else logging.INFO)
    vault = Path(args.vault)
    if not vault.exists():
        print(f"Vault path does not exist: {vault}", file=sys.stderr)
        return 1
    mode = stored_mode(vault)
    if mode and not ExportProfile.for_mode(mode).zones:
        print(
            "Dieses Vault wurde mit --mode migrate exportiert. Die Dateien gehören "
            "dir; der Enhancer ändert dort nichts.",
            file=sys.stderr,
        )
        return 2
    if args.category and args.client_categories:
        print("Use either --category or --client-categories, not both.", file=sys.stderr)
        return 2

    enhancer = VaultEnhancer(
        vault, config=load_vault_config(vault, args.config), dry_run=args.dry_run
    )
    enhancer.load()
    if args.client_categories:
        names = CLIENT_CATEGORIES
    elif args.category:
        names = [args.category]
    else:
        enhancer.run_all()
        return 0
    for name in names:
        enhancer.run_category(name, apply_moves=args.apply)
    return 0


def _verify(args: argparse.Namespace) -> int:
    token = args.token or os.getenv("ASANA_TOKEN")
    return 0 if run_checks(token=token, vault_path=args.vault) else 1


def _report(args: argparse.Namespace) -> int:
    path = Path(args.vault) / "_Reports" / "Export-Report.md"
    if not path.is_file():
        print(f"Kein Bericht gefunden: {path}", file=sys.stderr)
        return 1
    text = path.read_text(encoding="utf-8")
    if args.umzug:
        start = text.find(f"\n{migration_status.HEADING}\n")
        if start < 0:
            print("Der Bericht hat keinen Umzugsstand (nur im Umzugs-Modus).", file=sys.stderr)
            return 1
        text = text[start + 1:]
    print(text)
    return 0


if __name__ == "__main__":
    main()
