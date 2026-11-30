"""
Mirror removals: move files of deleted, removed or completed tasks into
``_Archive/``.  Nothing is ever deleted, and without ``apply_archive`` the
candidates are only reported.
"""

import logging
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set

from src.api.client import AsanaApiClient, AsanaApiError, AsanaAuthError
from src.config import ARCHIVE_DIR, MY_TASKS_GID, ExporterSettings
from src.export.frontmatter import parse_frontmatter, render_frontmatter
from src.export.mode import ExportProfile
from src.export.run import Project, RunLog
from src.export.state import ExportState
from src.export.writer import VaultWriter
from src.utils.files import content_hash

logger = logging.getLogger(__name__)

REMOVED = "removed"
UNEXPORTED = "unexported"
COMPLETED = "completed"

ARCHIVE_FOLDERS = {
    REMOVED: "Removed in Asana",
    UNEXPORTED: "Not in exported projects",
    COMPLETED: "Completed",
}


def is_unmodified(path: Path, record: Dict, profile: ExportProfile) -> bool:
    """Whether *path* still has the content of the last export."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return False
    return content_hash(profile.hashable(text)) == record.get("content_hash")


def move_project_folder(
    writer: VaultWriter,
    state: ExportState,
    profile: ExportProfile,
    project_id: str,
    old: str,
    new: str,
) -> str:
    """Move a project folder and fix stored paths, links and embeds.

    Returns the folder the project has now (unchanged on a dry run).
    """
    vault = writer.vault_path
    target = writer.move_folder(vault / old, vault / new)
    if target is None:
        return old
    new = target.relative_to(vault).as_posix()
    state.set_project_folder(project_id, new)
    state.relocate(old, new)

    records = {}
    for task_id in state.task_ids():
        record = state.get_task_record(task_id) or {}
        if record.get("file"):
            records[vault / record["file"]] = (task_id, record)
    stubs = {vault / p: (task, project) for task, project, p in state.references()}
    for path in vault.rglob("*.md"):
        if "_Backups" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        changed = text.replace(f"[[{old}/", f"[[{new}/")
        if changed == text:
            continue
        task_id, record = records.get(path, (None, None))
        was_unmodified = record and is_unmodified(path, record, profile)
        stub = stubs.get(path)
        untouched_stub = stub and state.get_reference_hash(*stub) == content_hash(text)
        writer.write(path, changed)
        if untouched_stub:
            state.set_reference_hash(*stub, content_hash(changed))
        if was_unmodified:
            state.update_task(task_id, content_hash=content_hash(profile.hashable(changed)))
    return new


class Archiver:
    def __init__(
        self,
        settings: ExporterSettings,
        api: AsanaApiClient,
        state: ExportState,
        writer: VaultWriter,
        log: RunLog,
        resolve: Callable[[str, Optional[Dict]], Optional[Path]],
        profile: ExportProfile,
    ) -> None:
        self.settings = settings
        self.vault = settings.vault_path
        self.api = api
        self.state = state
        self.writer = writer
        self.log = log
        self.resolve = resolve
        self.profile = profile

    def run(self, loaded: Dict[str, Project], known_projects: Set[str]) -> None:
        """Archive what is gone.

        Args:
            loaded:         Projects whose task list was loaded completely.
            known_projects: All project GIDs that exist for this export, loaded
                            or not.  Others have vanished from Asana.
        """
        listed = {
            gid: {t.get("gid") for t in p.tasks} for gid, p in loaded.items()
        }
        evaluated = set(listed)
        vanished: Set[str] = set()
        if not self.settings.project_filter:
            vanished = {
                gid
                for gid, folder in self.state.project_folders().items()
                # Folders already in the archive stay as they are
                if gid not in known_projects
                and gid != MY_TASKS_GID
                and not folder.startswith(f"{ARCHIVE_DIR}/")
            }
            evaluated |= vanished

        still_in_use = self._archive_missing_tasks(
            evaluated, vanished, listed, known_projects
        )
        self._archive_completed(loaded)
        self._archive_references(evaluated, listed)
        self._archive_project_folders(vanished - still_in_use)

    # ------------------------------------------------------------------

    def _archive_missing_tasks(
        self,
        evaluated: Set[str],
        vanished: Set[str],
        listed: Dict[str, Set[str]],
        known_projects: Set[str],
    ) -> Set[str]:
        """Returns the projects that still hold tasks of the export."""
        still_in_use: Set[str] = set()
        all_listed = set().union(*listed.values()) if listed else set()
        folders = self.state.project_folders()
        for task_id in self.state.task_ids():
            record = self.state.get_task_record(task_id) or {}
            project_id = record.get("project_gid")
            if record.get("archived") in (REMOVED, UNEXPORTED):
                continue
            if project_id not in evaluated or task_id in all_listed:
                continue
            try:
                details = self.api.get_task_details(task_id)
            except AsanaAuthError:
                raise
            except AsanaApiError as exc:
                self.log.failure(task_id, task_id, folders.get(project_id, ""), "archive", exc)
                continue
            projects = {p.get("gid") for p in (details or {}).get("projects") or []}
            if details is None:
                reason = REMOVED
            elif projects & known_projects:
                still_in_use.add(project_id)  # e.g. a project that failed to load
                continue
            elif project_id in vanished and project_id in projects:
                continue  # project archived: the task moves with its folder
            else:
                reason = UNEXPORTED
            self._archive_task(task_id, reason, folders.get(project_id, "Unknown"))
        return still_in_use

    def _archive_completed(self, loaded: Dict[str, Project]) -> None:
        if not self.settings.archive_completed:
            return
        folders = self.state.project_folders()
        completed = {
            t["gid"] for p in loaded.values() for t in p.tasks if t.get("completed")
        }
        for task_id in sorted(completed):
            record = self.state.get_task_record(task_id)
            if record and not record.get("archived"):
                folder = folders.get(record.get("project_gid"), "Unknown")
                self._archive_task(task_id, COMPLETED, folder)

    def _archive_task(self, task_id: str, reason: str, project_folder: str) -> None:
        record = self.state.get_task_record(task_id)
        path = self.resolve(task_id, record)
        if not path:
            self.state.update_task(task_id, archived=reason)
            return
        source = path.relative_to(self.vault).as_posix()
        folder = self.vault / ARCHIVE_DIR / ARCHIVE_FOLDERS[reason] / Path(project_folder).name
        if not self._apply():
            self.log.add("would_archive", {"reason": reason, "from": source})
            return

        was_unmodified = is_unmodified(path, record, self.profile)
        target = self.writer.move(path, folder)
        # A file of the user is moved but not rewritten
        if reason == REMOVED and (self.profile.zones or was_unmodified):
            self._mark_removed(target)
        changes = {"file": target.relative_to(self.vault).as_posix(), "archived": reason}
        if was_unmodified:
            changes["content_hash"] = content_hash(
                self.profile.hashable(target.read_text(encoding="utf-8"))
            )
        self.state.update_task(task_id, **changes)
        self.log.add(
            "archived", {"reason": reason, "from": source, "to": changes["file"]}
        )

    def _mark_removed(self, path: Path) -> None:
        try:
            data, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            return
        if data and data.get("type") != "note":
            data["status"] = "removed"
            data["removed_detected_at"] = date.today()
            self.writer.write(path, render_frontmatter(data) + body)

    def _archive_references(
        self, evaluated: Set[str], listed: Dict[str, Set[str]]
    ) -> None:
        folders = self.state.project_folders()
        for task_id, project_id, stored in self.state.references():
            if project_id not in evaluated or task_id in listed.get(project_id, ()):
                continue
            path = self.vault / stored
            if path.is_file():
                if not self._apply():
                    self.log.add("would_archive", {"reason": "reference", "from": stored})
                    continue
                folder = Path(folders.get(project_id, "Unknown")).name
                target = self.writer.move(
                    path, self.vault / ARCHIVE_DIR / ARCHIVE_FOLDERS[REMOVED] / folder
                )
                self.log.add(
                    "archived",
                    {
                        "reason": "reference",
                        "from": stored,
                        "to": target.relative_to(self.vault).as_posix(),
                    },
                )
            self.state.remove_reference(task_id, project_id)

    def _archive_project_folders(self, vanished: Set[str]) -> None:
        """Move the folders of projects that are gone from Asana."""
        folders = self.state.project_folders()
        for project_id in sorted(vanished):
            relative = folders[project_id]
            folder = self.vault / relative
            if not folder.is_dir():
                continue
            if not self._apply():
                self.log.add("would_archive", {"reason": "project", "from": relative})
                continue
            new = move_project_folder(
                self.writer, self.state, self.profile, project_id, relative,
                f"{ARCHIVE_DIR}/Projects/{folder.name}",
            )
            self.log.add("archived", {"reason": "project", "from": relative, "to": new})

    def _apply(self) -> bool:
        return self.settings.apply_archive and not self.settings.dry_run
