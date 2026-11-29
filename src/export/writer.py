"""
All changes the exporter makes to the vault go through ``VaultWriter``, so that
a dry run can switch every one of them off.
"""

import logging
from pathlib import Path
from typing import Optional

from src.export.state import ExportState
from src.utils.files import atomic_write_text
from src.vault.safety import VaultActions

logger = logging.getLogger(__name__)


class VaultWriter:
    def __init__(self, vault_path: Path, state: ExportState, dry_run: bool) -> None:
        self.vault_path = vault_path
        self.state = state
        self.dry_run = dry_run
        self._actions = VaultActions(vault_path)

    def make_folder(self, path: Path) -> None:
        if not self.dry_run:
            path.mkdir(parents=True, exist_ok=True)

    def write(self, path: Path, text: str) -> None:
        """Write *text* unless the file already has exactly this content."""
        if self.dry_run:
            return
        if path.is_file() and path.read_bytes() == text.encode("utf-8"):
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, text)

    def backup(self, path: Path) -> Optional[Path]:
        """Copy a file to ``_Backups/`` before its content is replaced."""
        if self.dry_run:
            return None
        return self._actions.backup(path)

    def move(self, source: Path, folder: Path) -> Optional[Path]:
        """Move a file with backup; returns the new path (``None`` on dry run)."""
        if self.dry_run:
            return None
        return self._actions.move(source, folder)

    def move_folder(self, source: Path, target: Path) -> Optional[Path]:
        if self.dry_run:
            return None
        return self._actions.move_folder(source, target)

    def remove(self, path: Path) -> None:
        """Delete a generated file (a backup is kept)."""
        if not self.dry_run:
            self._actions.remove(path)

    def save_state(self) -> None:
        if not self.dry_run:
            self.state.save()

    def save_state_if_due(self) -> None:
        if not self.dry_run:
            self.state.save_if_due()
