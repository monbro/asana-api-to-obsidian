"""
Centralized logging configuration.

All entry-point scripts call configure_logging() once at startup so that
every module shares a consistent format and level instead of each script
calling basicConfig() independently.
"""

import logging
from pathlib import Path
from typing import Optional

from src.utils.files import safe_delete

LOG_FORMAT = "%(asctime)s - %(levelname)s - %(message)s"


def configure_logging(
    level: int = logging.INFO,
    fmt: str = LOG_FORMAT,
    log_file: Optional[Path] = None,
) -> Optional[logging.Handler]:
    """Configure the root logger.

    Args:
        level:    Logging level (e.g. logging.DEBUG, logging.INFO).
        fmt:      Log record format string.
        log_file: Also write to this file.

    Returns:
        The file handler (pass it to ``close_log_file()``) or ``None``.
    """
    logging.basicConfig(level=level, format=fmt)
    root = logging.getLogger()
    root.setLevel(level)
    if log_file is None:
        return None
    log_file.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_file, encoding="utf-8")
    handler.setFormatter(logging.Formatter(fmt))
    root.addHandler(handler)
    return handler


def close_log_file(handler: logging.Handler) -> None:
    logging.getLogger().removeHandler(handler)
    handler.close()


def rotate_logs(folder: Path, keep: int = 20) -> None:
    """Delete all but the newest *keep* export logs."""
    for old in sorted(folder.glob("export-*.log"))[:-keep]:
        safe_delete(old, dry_run=False, expendable=True)
