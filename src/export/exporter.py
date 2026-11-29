"""
Export orchestration: coordinates the API client, state manager, and formatter.

``AsanaExporter`` is responsible only for the high-level workflow:
- verifying auth
- iterating projects and tasks
- pre-fetching all data that the formatter needs
- writing files to disk
- updating export state

It does **not** contain any markdown string-building logic (→ formatter)
or HTTP code (→ api client).
"""

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.api.client import AsanaApiClient, AsanaApiError, AsanaAuthError
from src.config import ExporterSettings, SUBTASK_FETCH_DEPTH
from src.export.formatter import MarkdownFormatter
from src.export.gid_index import GidIndex
from src.export.state import ExportState
from src.export.zones import hashable_text, merge_preserved
from src.utils.files import PathAllocator, content_hash, sanitize_filename

logger = logging.getLogger(__name__)


class ExportResult(Enum):
    """Outcome of one export run."""

    OK = "ok"
    PARTIAL = "partial"
    FATAL = "fatal"
    INTERRUPTED = "interrupted"


class AsanaExporter:
    """Orchestrates a full Asana workspace export to an Obsidian vault.

    Dependencies are injected so each layer can be tested independently.

    Usage::

        from pathlib import Path
        from src.config import ExporterSettings
        from src.export.exporter import AsanaExporter

        settings = ExporterSettings(token="...", vault_path=Path("./vault"))
        exporter = AsanaExporter(settings)
        exporter.export_workspace()
    """

    def __init__(self, settings: ExporterSettings) -> None:
        self.settings = settings
        self.vault_path: Path = settings.vault_path
        self.api = AsanaApiClient(settings.token, settings.requests_per_minute)
        self.state = ExportState(settings.vault_path, load=not settings.rebuild_state)
        self.paths = PathAllocator()
        self.gid_index = GidIndex(settings.vault_path)
        self.formatter = MarkdownFormatter()
        self.vault_path.mkdir(parents=True, exist_ok=True)
        self._stats = self._init_stats()
        self._stats_lock = threading.Lock()
        self._failures: List[Dict[str, str]] = []
        # One lock per attachment: different files download in parallel
        self._attachment_locks: Dict[str, threading.Lock] = {}
        self._conflicts: List[Dict[str, str]] = []
        self._run_started_at: Optional[datetime] = None
        logger.info("Initialized exporter for vault at: %s", self.vault_path)

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def export_workspace(self) -> ExportResult:
        """Export the entire Asana workspace to the vault.

        Returns:
            ``OK``, ``PARTIAL`` (some items failed), ``FATAL`` (run aborted)
            or ``INTERRUPTED``.
        """
        logger.info("=" * 60)
        logger.info("Starting Asana to Obsidian Export")
        logger.info("=" * 60)

        self._stats = self._init_stats()
        self._failures = []
        self._conflicts = []
        self._run_started_at = datetime.now(timezone.utc)
        exported_count = 0
        result = ExportResult.OK
        try:
            user = self.api.get_user_info()
            logger.info("Authenticated as: %s", user.get("name", "Unknown"))
            self._create_gitignore()
            self.gid_index = GidIndex(self.vault_path)
            if self.settings.rebuild_state:
                self._rebuild_state()

            projects = self._get_projects_to_export()
            if projects is None:
                result = ExportResult.FATAL
            elif not projects:
                logger.warning("No projects found.")
            for project in projects or []:
                if self._export_one_project(project):
                    exported_count += 1
        except KeyboardInterrupt:
            logger.warning("Interrupted. Saving state.")
            result = ExportResult.INTERRUPTED
        except (AsanaApiError, OSError) as exc:
            logger.error("Export aborted: %s", exc)
            result = ExportResult.FATAL
        finally:
            try:
                self.state.update_last_run()
                if result is ExportResult.OK:
                    self.state.update_last_sync()
                self.state.save()
            except OSError as exc:
                logger.error("Could not save state file: %s", exc)
                result = ExportResult.FATAL

        if result is ExportResult.OK and self._failures:
            result = ExportResult.PARTIAL
        self._finalize_export(exported_count, result)
        return result

    def _rebuild_state(self) -> None:
        """Fill the empty state from the files already in the vault.

        Hashes and timestamps stay empty, so every task is rewritten where it is.
        """
        for task_id, path in self.gid_index.tasks.items():
            self.state.set_task_path(task_id, self._to_relative(path))
        for ref, path in self.gid_index.references.items():
            self.state.set_reference_path(
                ref.task_gid, ref.project_gid, self._to_relative(path)
            )
        self.state.save()
        logger.info("Rebuilt state: %d tasks found.", len(self.gid_index.tasks))

    def _to_relative(self, path: Path) -> str:
        return path.relative_to(self.vault_path).as_posix()

    # ------------------------------------------------------------------
    # Project-level export
    # ------------------------------------------------------------------

    def export_project(self, project: Dict) -> None:
        """Export all root tasks from *project* and create INDEX.md.

        Args:
            project: Project dict from Asana API.

        Raises:
            AsanaApiError: If the task list or sections cannot be loaded.  In
                that case no project files are written.
        """
        project_id, project_name = self._get_project_identity(project)
        logger.info("Exporting project: %s", project_name)

        # Load everything first so that partial data never replaces good files
        tasks = self.api.get_project_tasks(project_id)
        sections = self.api.get_project_sections(project_id)
        logger.info("Found %d tasks in %s.", len(tasks), project_name)

        project_folder = self._ensure_project_folder(project_name)
        success_count = self._export_project_tasks(
            tasks,
            project_id,
            project_name,
            project_folder,
        )
        self._write_project_readme(project, project_folder)
        self._write_project_index(project_name, tasks, sections, project_folder)
        self._log_project_summary(project_name, tasks, success_count)

    def _export_one_project(self, project: Dict) -> bool:
        project_id, project_name = self._get_project_identity(project)
        try:
            self.export_project(project)
        except AsanaAuthError:
            raise
        except Exception as exc:
            logger.error("Failed to export project %s: %s", project_name, exc)
            self._increment_stat("projects_failed")
            self._record_failure(project_id, project_name, project_name, "project", exc)
            return False
        self.state.save()
        return True

    def _record_failure(
        self, gid: str, name: str, project: str, stage: str, error: Exception
    ) -> None:
        with self._stats_lock:
            self._failures.append(
                {
                    "gid": gid,
                    "name": name,
                    "project": project,
                    "stage": stage,
                    "error": str(error),
                }
            )

    # ------------------------------------------------------------------
    # Task-level export
    # ------------------------------------------------------------------

    def export_task(
        self,
        task: Dict,
        project_name: str,
        project_folder: Path,
    ) -> bool:
        """Export a single root task to a markdown file.

        Fetches full task details, pre-fetches subtasks and stories, downloads
        attachments, then delegates formatting to ``MarkdownFormatter``.

        Args:
            task:           Lightweight task dict from ``get_project_tasks()``.
            project_name:   Human-readable project name.
            project_folder: Directory to write the markdown file in.

        Returns:
            ``True`` on success.  Failures are recorded for the summary.

        Raises:
            AsanaAuthError: If Asana rejects the token.
        """
        task_id = task.get("gid")

        if task.get("parent"):
            return True  # Subtasks are embedded in the parent

        record = self.state.get_task_record(task_id)
        # The completed filter only keeps new tasks out; exported ones stay current
        if not record and not self._should_include_completed(task):
            logger.debug(
                "Skipping completed task %s – %s.", task_id, task.get("name")
            )
            self._increment_stat("tasks_skipped_completed")
            return True

        stage = "task_details"
        try:
            stage = "write"
            file_path = self._resolve_task_path(task_id, record)
            # The task list already has modified_at: no detail request needed
            if file_path and not self._should_update_remote(
                record, task.get("modified_at")
            ):
                return self._skip_unchanged(task_id)

            stage = "task_details"
            full_task = self.api.get_task_details(task_id)
            if not full_task:
                raise AsanaApiError("task no longer exists", f"tasks/{task_id}", 404)
            remote_modified_at = full_task.get("modified_at")
            if file_path and not self._should_update_remote(record, remote_modified_at):
                return self._skip_unchanged(task_id)

            stage = "write"
            existing_path = file_path
            file_path, should_skip = self._handle_conflicts(task, file_path, record)
            if should_skip:
                self._increment_stat("tasks_skipped_conflict")
                return True

            stage = "subtasks"
            subtasks, level1, nested = self._collect_subtasks(task_id)
            stage = "stories"
            stories = self._collect_stories(task_id)
            stage = "attachment"
            errors: List[AsanaApiError] = []
            downloaded = self._download_task_attachments(
                full_task, project_folder, errors
            )
            subtask_attachments = self._download_subtask_attachments(
                subtasks, project_folder, errors
            )

            stage = "write"
            markdown = self._build_task_markdown(
                full_task,
                project_name,
                downloaded,
                level1,
                nested,
                stories,
                subtask_attachments,
            )

            if file_path is None:
                file_path = self._default_path(task, project_folder)

            markdown = self._keep_local_parts(markdown, existing_path)
            self._write_task_markdown(file_path, markdown)

            is_new = record is None
            # Without a remote timestamp the next run exports the task again
            exported_modified_at = None if errors else remote_modified_at
            if existing_path and file_path != existing_path:
                self._record_conflict(
                    task_id, record, existing_path, file_path, exported_modified_at
                )
            else:
                self.state.mark_task_exported(
                    task_id,
                    self._to_relative(file_path),
                    asana_modified_at=exported_modified_at,
                    content_hash=content_hash(hashable_text(markdown)),
                )
            self._increment_stat("tasks_new" if is_new else "tasks_updated")
            if errors:
                self._increment_stat("tasks_failed")
                for error in errors:
                    self._record_failure(
                        task_id, task.get("name", ""), project_name, "attachment", error
                    )
                return False
            logger.info("Exported task: %s", task.get("name", "Untitled"))
            return True

        except AsanaAuthError:
            raise
        except Exception as exc:
            logger.error("Failed to export task %s (%s): %s", task_id, stage, exc)
            self._increment_stat("tasks_failed")
            self._record_failure(
                task_id, task.get("name", ""), project_name, stage, exc
            )
            return False

    def _record_conflict(
        self,
        task_id: str,
        record: Dict,
        original: Path,
        copy: Path,
        modified_at: Optional[str],
    ) -> None:
        """Keep tracking the original; remember that this version was copied."""
        self.state.mark_task_exported(
            task_id,
            self._to_relative(original),
            asana_modified_at=modified_at,
            content_hash=record.get("content_hash"),
        )
        conflict = {
            "task_gid": task_id,
            "file": self._to_relative(original),
            "copy": self._to_relative(copy),
            "at": datetime.now().isoformat(timespec="seconds"),
        }
        self.state.add_conflict(conflict)
        with self._stats_lock:
            self._conflicts.append(conflict)

    def _skip_unchanged(self, task_id: str) -> bool:
        logger.debug("Task %s unchanged, skipping.", task_id)
        self._increment_stat("tasks_unchanged")
        return True

    def _get_projects_to_export(self) -> Optional[List[Dict]]:
        """Return the projects to export, ``None`` if the filter matches none."""
        projects = self.api.get_projects()

        if self.settings.project_filter:
            needle = self.settings.project_filter.lower()
            filtered = [p for p in projects if p.get("name", "").lower() == needle]
            if not filtered:
                logger.error(
                    "No project found matching --project filter: %s",
                    self.settings.project_filter,
                )
                return None
            logger.info(
                "Project filter active: exporting only '%s'.",
                self.settings.project_filter,
            )
            return filtered

        return projects

    def _finalize_export(self, exported_count: int, result: ExportResult) -> None:
        with self._stats_lock:
            self._stats["projects_exported"] = exported_count
        self._write_summary_json(result)

        logger.info("=" * 60)
        logger.info(
            "Export complete! Exported %d projects in %s.",
            exported_count,
            self._format_run_duration(),
        )
        logger.info("Vault location: %s", self.vault_path)
        self._log_diff_report()
        logger.info("=" * 60)
        logger.info(
            "Result: %s (%d failures).", result.value.upper(), len(self._failures)
        )

    def _get_project_identity(self, project: Dict) -> Tuple[str, str]:
        return project.get("gid"), project.get("name", "Untitled")

    def _ensure_project_folder(self, project_name: str) -> Path:
        project_folder = self.vault_path / sanitize_filename(project_name)
        project_folder.mkdir(parents=True, exist_ok=True)
        return project_folder

    def _write_project_readme(self, project: Dict, project_folder: Path) -> None:
        readme_content = self.formatter.format_project_readme(project)
        (project_folder / "README.md").write_text(readme_content, encoding="utf-8")

    def _export_project_tasks(
        self,
        tasks: List[Dict],
        project_id: str,
        project_name: str,
        project_folder: Path,
    ) -> int:
        root_tasks = [t for t in tasks if not t.get("parent")]
        success_count = 0

        executor = ThreadPoolExecutor(max_workers=self.settings.max_workers)
        try:
            futures = [
                executor.submit(
                    self._export_project_task,
                    task,
                    project_id,
                    project_name,
                    project_folder,
                )
                for task in root_tasks
            ]
            for future in as_completed(futures):
                if future.result():
                    success_count += 1
                self.state.save_if_due()
        finally:
            # On interrupt or abort: drop queued tasks, let running ones finish
            executor.shutdown(wait=True, cancel_futures=True)

        return success_count

    def _export_project_task(
        self,
        task: Dict,
        project_id: str,
        project_name: str,
        project_folder: Path,
    ) -> bool:
        task_projects = task.get("projects") or []
        is_primary = True
        if task_projects and not self.settings.project_filter:
            is_primary = task_projects[0].get("gid") == project_id

        if is_primary:
            return self.export_task(task, project_name, project_folder)

        try:
            self._write_reference_file(task, project_id, project_name, project_folder)
        except Exception as exc:
            logger.error("Failed to create reference for task %s: %s", task.get("gid"), exc)
            self._record_failure(
                task.get("gid"), task.get("name", ""), project_name, "reference", exc
            )
            return False
        self._increment_stat("reference_files")
        return True

    def _write_project_index(
        self,
        project_name: str,
        tasks: List[Dict],
        sections: List[Dict],
        project_folder: Path,
    ) -> None:
        index_content = self.formatter.format_project_index(project_name, tasks, sections)
        index_path = project_folder / "INDEX.md"
        index_content = self._keep_local_parts(index_content, index_path)
        index_path.write_text(index_content, encoding="utf-8")
        logger.info("Created project index for %s.", project_name)

    def _log_project_summary(
        self,
        project_name: str,
        tasks: List[Dict],
        success_count: int,
    ) -> None:
        root_tasks = [t for t in tasks if not t.get("parent")]
        logger.info(
            "Exported %d/%d root tasks from %s.",
            success_count,
            len(root_tasks),
            project_name,
        )

    def _handle_conflicts(
        self,
        task: Dict,
        file_path: Optional[Path],
        record: Optional[Dict],
    ) -> Tuple[Optional[Path], bool]:
        if file_path and file_path.exists():
            local_modified = self._is_local_modified(file_path, record)
            if local_modified:
                if self.settings.conflict_policy == "skip":
                    logger.info(
                        "Local edits detected for %s; skipping due to policy.",
                        task.get("name"),
                    )
                    return file_path, True
                if self.settings.conflict_policy == "copy":
                    return self._conflict_copy_path(file_path), False
        return file_path, False

    def _collect_subtasks(
        self, task_id: str
    ) -> tuple[Dict[str, List[Dict]], List[Dict], Dict[str, List[Dict]]]:
        subtasks = self._fetch_subtasks_recursive(task_id, depth=1)
        level1 = subtasks.get(task_id, [])
        nested: Dict[str, List] = {}
        for sub in level1:
            sub_id = sub.get("gid", "")
            nested[sub_id] = subtasks.get(sub_id, [])
        return subtasks, level1, nested

    def _collect_stories(self, task_id: str) -> List[Dict]:
        return self.api.get_task_stories(task_id)

    def _download_task_attachments(
        self,
        full_task: Dict,
        project_folder: Path,
        errors: List[AsanaApiError],
    ) -> List[Dict[str, str]]:
        downloaded = []
        for att in (full_task.get("attachments") or []):
            try:
                rel_path = self._resolve_attachment(att, project_folder)
            except AsanaAuthError:
                raise
            except AsanaApiError as exc:
                logger.error("Attachment download failed: %s", exc)
                errors.append(exc)
                continue
            if rel_path:
                downloaded.append(
                    {"name": att.get("name", "attachment"), "path": rel_path}
                )
        return downloaded

    def _download_subtask_attachments(
        self,
        subtasks: Dict[str, List[Dict]],
        project_folder: Path,
        errors: List[AsanaApiError],
    ) -> Dict[str, List[Dict[str, str]]]:
        subtask_attachments: Dict[str, List] = {}
        all_subtasks = [s for subs in subtasks.values() for s in subs]
        for sub in all_subtasks:
            sub_downloaded = self._download_task_attachments(sub, project_folder, errors)
            if sub_downloaded:
                subtask_attachments[sub.get("gid", "")] = sub_downloaded
        return subtask_attachments

    def _resolve_attachment(self, attachment: Dict, project_folder: Path) -> Optional[str]:
        """Return the vault-relative path of an attachment, downloading it if needed."""
        attachment_id = attachment.get("gid")
        if not attachment_id:
            return None
        with self._stats_lock:
            lock = self._attachment_locks.setdefault(attachment_id, threading.Lock())

        with lock:
            cached = self.state.get_attachment_path(attachment_id)
            if cached and (self.vault_path / cached).is_file():
                self._increment_stat("attachments_skipped")
                return cached
            file_path = self.api.download_attachment(
                attachment, project_folder, self.paths.allocate
            )
            if not file_path:
                return None
            relative = self._to_relative(file_path)
            self.state.mark_attachment_downloaded(attachment_id, relative)
        self._increment_stat("attachments_downloaded")
        return relative

    def _build_task_markdown(
        self,
        full_task: Dict,
        project_name: str,
        downloaded: List[Dict[str, str]],
        level1: List[Dict],
        nested: Dict[str, List[Dict]],
        stories: List[Dict],
        subtask_attachments: Dict[str, List[Dict[str, str]]],
    ) -> str:
        return self.formatter.format_task_markdown(
            full_task,
            project_name,
            downloaded_attachments=downloaded,
            subtasks=level1,
            nested_subtasks=nested,
            stories=stories,
            subtask_attachments=subtask_attachments,
            frontmatter=self.settings.frontmatter,
        )

    @staticmethod
    def _keep_local_parts(markdown: str, existing: Optional[Path]) -> str:
        """Carry zones and enhancer fields of an existing file into *markdown*."""
        if not (existing and existing.is_file()):
            return markdown
        try:
            old = existing.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            logger.warning("%s is not valid UTF-8, its notes cannot be kept.", existing)
            return markdown
        return merge_preserved(markdown, old)

    def _default_path(self, task: Dict, project_folder: Path) -> Path:
        filename = sanitize_filename(task.get("name") or "") or "untitled"
        return self.paths.allocate(project_folder / f"{filename}.md")

    def _write_task_markdown(self, file_path: Path, markdown: str) -> None:
        file_path.write_text(markdown, encoding="utf-8")

    def _increment_stat(self, key: str) -> None:
        with self._stats_lock:
            self._stats[key] += 1

    def _init_stats(self) -> Dict[str, int]:
        return {
            "projects_exported": 0,
            "projects_failed": 0,
            "tasks_new": 0,
            "tasks_updated": 0,
            "tasks_unchanged": 0,
            "tasks_skipped_completed": 0,
            "tasks_skipped_conflict": 0,
            "tasks_failed": 0,
            "reference_files": 0,
            "attachments_downloaded": 0,
            "attachments_skipped": 0,
        }

    def _log_diff_report(self) -> None:
        logger.info("Diff report:")
        logger.info(
            "  Tasks new: %d | updated: %d | unchanged: %d",
            self._stats["tasks_new"],
            self._stats["tasks_updated"],
            self._stats["tasks_unchanged"],
        )
        logger.info(
            "  Skipped completed: %d | skipped conflicts: %d | failed: %d",
            self._stats["tasks_skipped_completed"],
            self._stats["tasks_skipped_conflict"],
            self._stats["tasks_failed"],
        )
        logger.info(
            "  Attachments downloaded: %d | reused: %d",
            self._stats["attachments_downloaded"],
            self._stats["attachments_skipped"],
        )
        if self._stats["reference_files"]:
            logger.info("  Reference files created: %d", self._stats["reference_files"])

    def _format_run_duration(self) -> str:
        if not self._run_started_at:
            return "unknown duration"

        now = datetime.now(timezone.utc)
        total_seconds = max(0, int((now - self._run_started_at).total_seconds()))
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)

        if hours:
            return f"{hours}h {minutes}m {seconds}s"
        if minutes:
            return f"{minutes}m {seconds}s"
        return f"{seconds}s"

    def _write_summary_json(self, result: ExportResult) -> None:
        if not self._run_started_at:
            return

        now = datetime.now(timezone.utc)
        duration_seconds = (now - self._run_started_at).total_seconds()
        summary = {
            "result": result.value,
            "failures": self._failures,
            "conflicts": self._conflicts,
            "api": self.api.stats,
            "started_at": self._run_started_at.isoformat(),
            "finished_at": now.isoformat(),
            "duration_seconds": round(duration_seconds, 2),
            "stats": self._stats,
            "settings": {
                "include_completed": self.settings.include_completed,
                "completed_within_days": self.settings.completed_within_days,
                "project_filter": self.settings.project_filter,
                "conflict_policy": self.settings.conflict_policy,
                "max_workers": self.settings.max_workers,
            },
        }

        summary_path = self.vault_path / ".asana_export_summary.json"
        try:
            summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            logger.info("Wrote summary to %s.", summary_path)
        except OSError as exc:
            logger.error("Could not write summary JSON: %s", exc)

    def _should_include_completed(self, task: Dict) -> bool:
        if not task.get("completed", False):
            return True

        if self.settings.completed_within_days is not None:
            completed_at = task.get("completed_at") or ""
            return self._completed_within_days(completed_at)

        return self.settings.include_completed

    def _completed_within_days(self, completed_at: str) -> bool:
        if not completed_at:
            return False
        try:
            parsed = datetime.fromisoformat(completed_at.replace("Z", "+00:00"))
        except ValueError:
            return False
        now = datetime.now(timezone.utc)
        delta = now - parsed.astimezone(timezone.utc)
        return delta.days <= self.settings.completed_within_days

    def _fetch_subtasks_recursive(
        self, task_id: str, depth: int
    ) -> Dict[str, List[Dict]]:
        """Return a mapping of {task_gid: [subtask_dicts]} up to SUBTASK_FETCH_DEPTH.

        Args:
            task_id: GID of the parent task.
            depth:   Current recursion depth (starts at 1).

        Returns:
            Dict where each key is a task GID and value is its direct subtasks.
        """
        result: Dict[str, List[Dict]] = {}
        subtasks = self.api.get_task_subtasks(task_id)
        result[task_id] = subtasks

        if depth < SUBTASK_FETCH_DEPTH:
            for sub in subtasks:
                sub_id = sub.get("gid", "")
                if sub_id and sub.get("num_subtasks", 0) > 0:
                    child_map = self._fetch_subtasks_recursive(sub_id, depth + 1)
                    result.update(child_map)

        return result

    def _resolve_task_path(
        self, task_id: str, record: Optional[Dict]
    ) -> Optional[Path]:
        """Return the existing file of a task, wherever it has been moved to."""
        stored = (record or {}).get("file")
        if stored and (self.vault_path / stored).is_file():
            return self.vault_path / stored
        found = self.gid_index.find_task(task_id)
        if found and record:
            self.state.set_task_path(task_id, self._to_relative(found))
        return found

    def _should_update_remote(
        self,
        record: Optional[Dict],
        remote_modified_at: Optional[str],
    ) -> bool:
        """Return True when the remote task changed or was never exported."""
        if self.settings.full_resync or not record:
            return True
        last_remote = record.get("asana_modified_at")
        if not last_remote:
            return True
        return last_remote != remote_modified_at

    def _is_local_modified(self, file_path: Path, record: Optional[Dict]) -> bool:
        """Return True if the local file content differs from last export."""
        if not record:
            return False
        expected_hash = record.get("content_hash")
        if not expected_hash:
            return False
        try:
            text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return True
        return content_hash(hashable_text(text)) != expected_hash

    def _conflict_copy_path(self, file_path: Path) -> Path:
        """Return a new path for a conflict copy of *file_path*."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H%M")
        conflict_name = (
            f"{file_path.stem} (Asana-Konflikt {timestamp}){file_path.suffix}"
        )
        return self.paths.allocate(file_path.parent / conflict_name)

    # ------------------------------------------------------------------
    # Reference file (task in multiple projects)
    # ------------------------------------------------------------------

    def _write_reference_file(
        self,
        task: Dict,
        project_id: str,
        current_project_name: str,
        project_folder: Path,
    ) -> None:
        """Create or refresh the cross-project reference stub (raises on failure)."""
        task_id = task.get("gid", "")
        task_projects = task.get("projects") or []
        primary_project_name = (
            task_projects[0].get("name", "Unknown") if task_projects else "Unknown"
        )
        content = self.formatter.format_reference_file(
            task, current_project_name, primary_project_name, project_id
        )

        stored = self.state.get_reference_path(task_id, project_id)
        path = self.vault_path / stored if stored else None
        if not (path and path.is_file()):
            path = self.gid_index.find_reference(task_id, project_id)
        if path is None:
            path = self._default_path(task, project_folder)

        content = self._keep_local_parts(content, path)
        if not (path.is_file() and path.read_text(encoding="utf-8") == content):
            path.write_text(content, encoding="utf-8")
            logger.debug("Wrote reference for %s.", task.get("name"))
        self.state.set_reference_path(task_id, project_id, self._to_relative(path))

    # ------------------------------------------------------------------
    # Vault setup
    # ------------------------------------------------------------------

    def _create_gitignore(self) -> None:
        """Ensure the vault has the exporter .gitignore entries."""
        block = """# Asana Obsidian Export

# Attachment files and media
attachments/
*.png
*.jpg
*.jpeg
*.gif
*.pdf
*.doc
*.docx
*.xls
*.xlsx
*.zip
*.tar
*.gz

# Obsidian cache
.obsidian/cache
.obsidian/plugins
.obsidian/workspace*

# System files
.DS_Store
Thumbs.db
*.pyc
__pycache__/

# Temporary files of the exporter
*.part
.asana_export.lock
_Reports/logs/
"""
        gitignore_path = self.vault_path / ".gitignore"
        if not gitignore_path.exists():
            gitignore_path.write_text(block)
            logger.info("Created .gitignore at %s.", gitignore_path)
            return

        existing = gitignore_path.read_text(encoding="utf-8")
        if "# Asana Obsidian Export" in existing:
            logger.debug(".gitignore already contains exporter entries.")
            return

        separator = "\n" if existing.endswith("\n") else "\n\n"
        gitignore_path.write_text(existing + separator + block, encoding="utf-8")
        logger.info("Appended exporter entries to .gitignore at %s.", gitignore_path)
