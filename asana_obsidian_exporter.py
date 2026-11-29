#!/usr/bin/env python3
"""
Asana to Obsidian Vault Exporter — entry point.

This file is a thin shim that parses CLI arguments and delegates all logic
to ``src.export.exporter.AsanaExporter``.

Usage::

    python3 asana_obsidian_exporter.py --vault ./my-vault

    # Or with an explicit token:
    python3 asana_obsidian_exporter.py --vault ./my-vault --token 1/abc...

    # Enable debug logging:
    python3 asana_obsidian_exporter.py --vault ./my-vault --debug

Environment variables:
    ASANA_TOKEN        Personal Access Token (alternative to --token flag).
    OBSIDIAN_VAULT_PATH   Default vault path (alternative to --vault flag).
"""

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from src.config import RATE_LIMIT_REQUESTS_PER_MINUTE, ExporterSettings
from src.export.exporter import AsanaExporter, ExportResult
from src.export.lock import LockedError, RunLock
from src.export.state import StateCorruptError
from src.utils.logging_config import close_log_file, configure_logging, rotate_logs


EXIT_CODES = {
    ExportResult.OK: 0,
    ExportResult.PARTIAL: 1,
    ExportResult.FATAL: 2,
    ExportResult.INTERRUPTED: 130,
}


def main() -> None:
    load_dotenv()

    parser = argparse.ArgumentParser(
        description="Export Asana workspace to an Obsidian vault."
    )
    parser.add_argument(
        "--token",
        help="Asana Personal Access Token (or set ASANA_TOKEN env var).",
    )
    parser.add_argument(
        "--vault",
        default=os.getenv("OBSIDIAN_VAULT_PATH"),
        required=not os.getenv("OBSIDIAN_VAULT_PATH"),
        help="Path to the Obsidian vault directory (created if it does not exist).",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable DEBUG-level logging.",
    )
    parser.add_argument(
        "--project",
        default=None,
        help=(
            "Export only the project whose name matches this value "
            "(case-insensitive). When omitted, all projects are exported."
        ),
    )
    parser.add_argument(
        "--conflict-policy",
        choices=["overwrite", "skip", "copy"],
        default="overwrite",
        help=(
            "When a remote task changed and the local file was edited: "
            "overwrite (default), skip, or copy (write a conflict copy)."
        ),
    )
    parser.add_argument(
        "--include-completed",
        action="store_true",
        help="Include completed tasks in the export.",
    )
    parser.add_argument(
        "--completed-days",
        type=int,
        default=None,
        help=(
            "Include completed tasks only if they were completed within the "
            "last N days. Overrides the default behavior of skipping completed tasks."
        ),
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=4,
        help="Maximum worker threads for bounded concurrency (default: 4).",
    )
    parser.add_argument(
        "--requests-per-minute",
        type=int,
        default=RATE_LIMIT_REQUESTS_PER_MINUTE,
        help=(
            "Global limit for Asana requests "
            f"(default: {RATE_LIMIT_REQUESTS_PER_MINUTE})."
        ),
    )
    parser.add_argument(
        "--full-resync",
        action="store_true",
        help="Rewrite all tasks even if unchanged; files stay where they are.",
    )
    parser.add_argument(
        "--rebuild-state",
        action="store_true",
        help="Discard the state file and rebuild it from the files in the vault.",
    )
    parser.add_argument(
        "--no-frontmatter",
        action="store_true",
        help="Do not write YAML frontmatter into task files.",
    )
    args = parser.parse_args()

    token = args.token or os.getenv("ASANA_TOKEN")
    if not token:
        sys.exit(
            "Asana token required. Set the ASANA_TOKEN environment variable "
            "or pass --token."
        )

    settings = ExporterSettings(
        token=token,
        vault_path=Path(args.vault),
        debug=args.debug,
        project_filter=args.project,
        conflict_policy=args.conflict_policy,
        include_completed=args.include_completed,
        completed_within_days=args.completed_days,
        max_workers=args.max_workers,
        requests_per_minute=args.requests_per_minute,
        frontmatter=not args.no_frontmatter,
        full_resync=args.full_resync,
        rebuild_state=args.rebuild_state,
    )
    settings.vault_path.mkdir(parents=True, exist_ok=True)
    try:
        with RunLock(settings.vault_path):
            sys.exit(EXIT_CODES[_run(settings)])
    except LockedError as exc:
        print(f"Ein anderer Export läuft bereits. {exc}", file=sys.stderr)
        sys.exit(EXIT_CODES[ExportResult.FATAL])


def _run(settings: ExporterSettings) -> ExportResult:
    """Run one export with its own log file."""
    log_folder = settings.vault_path / "_Reports" / "logs"
    handler = configure_logging(
        logging.DEBUG if settings.debug else logging.INFO,
        log_file=log_folder / f"export-{datetime.now():%Y%m%d-%H%M%S}.log",
    )
    try:
        rotate_logs(log_folder)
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
    finally:
        close_log_file(handler)


if __name__ == "__main__":
    main()
