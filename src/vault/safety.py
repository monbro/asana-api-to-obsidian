"""
Backup and protocol for local operations that move, delete or rewrite files.
"""

import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.utils.files import atomic_write_text, ensure_unique_path, safe_delete

logger = logging.getLogger(__name__)


class VaultActions:
    """One batch of file operations: shared backup folder and report.

    Nothing is created until the first action.
    """

    def __init__(self, vault_path: Path) -> None:
        self.vault_path = vault_path
        self._stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self._backup_root: Optional[Path] = None
        self._report: Optional[Path] = None

    def backup(self, path: Path) -> Path:
        """Copy *path* to ``_Backups/<timestamp>/<path relative to vault>``.

        Raises:
            ValueError: If *path* is outside the vault.
            OSError: If the copy fails.
        """
        relative = path.resolve().relative_to(self.vault_path.resolve())
        if self._backup_root is None:
            self._backup_root = ensure_unique_path(
                self.vault_path / "_Backups" / self._stamp
            )
        target = ensure_unique_path(self._backup_root / relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        return target

    def move_folder(self, source: Path, target: Path) -> Path:
        """Move the folder *source* to *target* (suffixed if taken)."""
        for path in source.rglob("*"):
            if path.is_file():
                self.backup(path)
        target = ensure_unique_path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        self.log("verschoben", source, target)
        return target

    def move(self, source: Path, destination: Path) -> Path:
        """Move *source* into the folder *destination* without overwriting."""
        self.backup(source)
        destination.mkdir(parents=True, exist_ok=True)
        target = ensure_unique_path(destination / source.name)
        shutil.move(str(source), str(target))
        self.log("verschoben", source, target)
        return target

    def remove(self, path: Path) -> bool:
        backup = self.backup(path)
        if not safe_delete(path, dry_run=False, expendable=True):
            return False
        self.log("gelöscht", path, backup)
        return True

    def overwrite(self, path: Path, content: str) -> None:
        """Write *content*, keeping a backup of an existing file."""
        if path.exists():
            if path.read_text(encoding="utf-8") == content:
                return
            self.backup(path)
            self.log("überschrieben", path)
        else:
            self.log("angelegt", path)
        atomic_write_text(path, content)

    def log(self, action: str, source: Path, target: Optional[Path] = None) -> None:
        if self._report is None:
            reports = self.vault_path / "_Reports"
            reports.mkdir(parents=True, exist_ok=True)
            self._report = ensure_unique_path(reports / f"vault-aktionen-{self._stamp}.md")
            self._report.write_text("# Vault-Aktionen\n\n", encoding="utf-8")
        line = f"- {action}: `{self._relative(source)}`"
        if target:
            line += f" → `{self._relative(target)}`"
        with open(self._report, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _relative(self, path: Path) -> str:
        try:
            return path.relative_to(self.vault_path).as_posix()
        except ValueError:
            return str(path)
