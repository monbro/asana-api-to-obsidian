"""
Export orchestration: coordinates the API client, state manager, and formatter.

A run has four phases:

1. load the task lists of all projects (nothing is written for a project whose
   list is incomplete),
2. export every task into its primary project,
3. archive what disappeared from Asana,
4. write reference files, ``README.md``, ``INDEX.md`` and the report.

Markdown is built by the formatter, HTTP lives in the API client, and every
change to the vault goes through ``VaultWriter``.
"""

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple, Union

from src.api.client import (
    AsanaApiClient,
    AsanaApiError,
    AsanaAuthError,
    ExternalLink,
    story_kind,
)
from src.config import (
    ARCHIVE_DIR,
    DATA_DIR,
    MY_TASKS_FOLDER,
    MY_TASKS_GID,
    SKIP_DIRS,
    TEMPLATE_DIR,
    ExporterSettings,
)
from src.export.archiver import (
    ARCHIVE_FOLDERS,
    COMPLETED,
    Archiver,
    move_project_folder,
)
from src.export.classify import NOTE, TASK, classify
from src.export import migration_status
from src.export.formatter import MarkdownFormatter, scope_to_project
from src.export.frontmatter import parse_frontmatter, real_section
from src.export.gid_index import GidIndex
from src.export.hold import toml_block, unknown_names
from src.export.html_markdown import rich_text
from src.export.links import PROJECT as PROJECT_LINK
from src.export.links import main_link, rewrite_links
from src.export.mode import ExportProfile, resolve_mode
from src.export.overview import (
    BOARD_FILENAME,
    OVERVIEW_FILENAME,
    PROJECTS_FILENAME,
    START_FILENAME,
    TASK_TEMPLATE,
    TASK_TEMPLATE_PATH,
    board_base,
    migrate_overview_base,
    overview_base,
    projects_base,
    start_page,
)
from src.export.project_summary import summarize
from src.export.people import PeopleCollector, without_people
from src.export.run import ExportResult, Project, RunLog
from src.export.state import ExportState, is_emptied, stored_mode
from src.export.writer import VaultWriter
from src.export.zones import merge_preserved
from src.utils.files import (
    PathAllocator,
    content_hash,
    readable_filename,
    safe_delete,
    sanitize_filename,
)

logger = logging.getLogger(__name__)

__all__ = ["AsanaExporter", "ExportResult"]

_REPORT_HISTORY = 10
_PROGRESS_EVERY = 25
# The plan tier or permissions may not offer status updates
_STATUS_UNAVAILABLE = (402, 403, 404)

_GITIGNORE = """# Asana Obsidian Export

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


class ConfigurationError(RuntimeError):
    """The run cannot start with these settings."""


class AsanaExporter:
    """Orchestrates a full Asana workspace export to an Obsidian vault.

    Usage::

        settings = ExporterSettings(token="...", vault_path=Path("./vault"))
        result = AsanaExporter(settings).export_workspace()
    """

    def __init__(self, settings: ExporterSettings) -> None:
        self.settings = settings
        self.vault_path: Path = settings.vault_path
        self.profile = ExportProfile.for_mode(
            resolve_mode(
                settings.mode, stored_mode(settings.vault_path), settings.rebuild_state
            )
        )
        self.conflict_policy = (
            settings.conflict_policy or self.profile.default_conflict_policy
        )
        self.include_completed, self.include_archived = (
            self.profile.everything if wanted is None else wanted
            for wanted in (settings.include_completed, settings.include_archived)
        )
        self.api = AsanaApiClient(
            settings.token,
            settings.requests_per_minute,
            field_details=self.profile.flat_fields,
            dependencies=self.profile.dependencies,
        )
        # Nothing visible left: start over, whatever the old state says
        emptied = is_emptied(settings.vault_path)
        self.state = ExportState(
            settings.vault_path, load=not (settings.rebuild_state or emptied)
        )
        if emptied and not settings.dry_run:
            self.state.discard_files()
        self.formatter = MarkdownFormatter(self.profile)
        self.people = PeopleCollector(settings.own_accounts)
        if settings.rebuild_state:
            # Even a run that fails early must not forget what the vault is
            self.state.mode = self.profile.name
        self.writer = VaultWriter(self.vault_path, self.state, settings.dry_run)
        self.writer.make_folder(self.vault_path)
        self.paths = PathAllocator()
        self.gid_index = GidIndex(self.vault_path)
        self.run_log = RunLog()
        self._lock = threading.Lock()
        # One lock per attachment: different files download in parallel
        self._attachment_locks: Dict[str, threading.Lock] = {}
        self._run_started_at: Optional[datetime] = None
        logger.info("Initialized exporter for vault at: %s", self.vault_path)

    @property
    def _stats(self) -> Dict[str, int]:
        return self.run_log.stats

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------

    def export_workspace(self) -> ExportResult:
        """Export the whole workspace.

        Returns:
            ``OK``, ``PARTIAL`` (some items failed), ``FATAL`` (run aborted)
            or ``INTERRUPTED``.
        """
        logger.info("=" * 60)
        logger.info("Starting Asana to Obsidian Export (mode: %s)", self.profile.name)
        logger.info("=" * 60)

        self.run_log = RunLog()
        self.people = PeopleCollector(self.settings.own_accounts)
        # Task GID → kind and name per project, for the dry run
        self._classified: Dict[str, Dict[str, List[str]]] = {}
        # Project name and its section names, as loaded
        self._sections: List[Tuple[str, List[str]]] = []
        self._migration_status: Optional[Dict] = None
        self._run_started_at = datetime.now(timezone.utc)
        result = ExportResult.OK
        try:
            self._export()
        except KeyboardInterrupt:
            logger.warning("Interrupted. Saving state.")
            result = ExportResult.INTERRUPTED
        except (AsanaApiError, ConfigurationError, OSError) as exc:
            logger.error("Export aborted: %s", exc)
            result = ExportResult.FATAL
        finally:
            try:
                self.state.update_last_run()
                if result is ExportResult.OK:
                    self.state.update_last_sync()
                self.writer.save_state()
            except OSError as exc:
                logger.error("Could not save state file: %s", exc)
                result = ExportResult.FATAL

        if result is ExportResult.OK and self.run_log.events["failures"]:
            result = ExportResult.PARTIAL
        self._finalize_export(result)
        return result

    def _export(self) -> None:
        user = self.api.get_user_info()
        name = user.get("name") or "Unknown"
        if "@" not in name:
            logger.info("Authenticated as: %s", name)
        self.people.allow(user.get("name"), user.get("email"))
        self._select_workspace(user.get("workspaces") or [])
        self.state.mode = self.profile.name
        self._create_gitignore()
        self._create_overview()
        if self.profile.start_page:
            self._create_user_files()
        self.gid_index = GidIndex(self.vault_path)
        if self.settings.rebuild_state:
            self._rebuild_state()

        selected, known = self._get_projects_to_export()
        projects = self._load_projects(selected)
        my_tasks = self._load_my_tasks()
        if my_tasks:
            projects[MY_TASKS_GID] = my_tasks
        if not projects and not selected:
            logger.warning("No projects found.")
        if self.profile.boards:
            self._collect_sections(projects)

        self._export_all_tasks(projects)

        known.add(MY_TASKS_GID)
        Archiver(
            self.settings, self.api, self.state, self.writer,
            self.run_log, self._resolve_task_path, self.profile,
        ).run(projects, known)

        new_pages = self._write_project_files(projects)
        if self.profile.wikilinks and not self.settings.dry_run:
            self._link_pass(projects, new_pages)
        if self.profile.start_page:
            self._create_start_page()
        if not self.profile.people:
            self._report_foreign_people(projects)
        if self.profile.migration_status and not self.settings.dry_run:
            self._collect_migration_status(projects)

    def _collect_migration_status(self, projects: Dict[str, Project]) -> None:
        limits = []
        if self.settings.project_filter:
            limits.append(f"nur Projekt „{self.settings.project_filter}“ geprüft")
        if not self.include_archived:
            limits.append("ohne archivierte Projekte (--no-archived)")
        events = self.run_log.events
        self._migration_status = migration_status.collect(
            self.vault_path,
            self.state,
            projects,
            self._is_wanted,
            events["failures"],
            events["skipped_local"],
            limits,
        )

    def _collect_sections(self, projects: Dict[str, Project]) -> None:
        self._sections = [
            (
                p.name,
                [n for s in p.sections if (n := real_section(s.get("name")))],
            )
            for p in projects.values()
        ]
        # Only a complete list tells whether a configured name is a typo
        if self.settings.project_filter or self._stats["projects_failed"]:
            return
        for name in unknown_names(
            self.settings.hold_sections, (n for _, names in self._sections for n in names)
        ):
            logger.warning("hold_sections: no project has a section '%s'.", name)
            self.run_log.add("unknown_hold_sections", name)

    def _select_workspace(self, workspaces: List[Dict]) -> None:
        wanted = self.settings.workspace
        if wanted:
            matches = [
                w for w in workspaces
                if wanted == w.get("gid") or wanted.casefold() == (w.get("name") or "").casefold()
            ]
        else:
            matches = workspaces
        if len(matches) != 1:
            available = ", ".join(f"{w.get('name')} ({w.get('gid')})" for w in workspaces)
            raise ConfigurationError(
                f"Choose one workspace with --workspace. Available: {available or 'none'}"
            )
        workspace_id = matches[0]["gid"]
        # Another workspace would make every task in the vault look deleted
        previous = self.state.workspace_id
        if previous and previous != workspace_id:
            raise ConfigurationError(
                f"This vault belongs to workspace {previous}, not {workspace_id}."
            )
        self.state.workspace_id = workspace_id
        self.api.use_workspace(workspace_id)

    def _rebuild_state(self) -> None:
        """Fill the empty state from the files already in the vault.

        Hashes and timestamps stay empty, so every task is rewritten where it is.
        """
        for task_id, path in self.gid_index.tasks.items():
            relative = self._to_relative(path)
            self.state.set_task_path(task_id, relative)
            if not self.profile.zones:
                # Tells unchanged tasks apart.  There is no hash, so changed
                # ones are never overwritten.
                text = path.read_text(encoding="utf-8", errors="replace")
                modified = parse_frontmatter(text)[0].get("modified")
                if isinstance(modified, str):
                    self.state.update_task(task_id, asana_modified_at=modified)
            for reason, folder in ARCHIVE_FOLDERS.items():
                if relative.startswith(f"{ARCHIVE_DIR}/{folder}/"):
                    self.state.update_task(task_id, archived=reason)
        for ref, path in self.gid_index.references.items():
            self.state.set_reference_path(
                ref.task_gid, ref.project_gid, self._to_relative(path)
            )
        self.state.mode = self.profile.name
        for readme in sorted(self.vault_path.rglob("README.md")):
            data, _ = parse_frontmatter(readme.read_text(encoding="utf-8", errors="replace"))
            if data.get("type") == "project" and data.get("asana_gid"):
                self.state.set_project_folder(
                    str(data["asana_gid"]), self._to_relative(readme.parent)
                )
        self.writer.save_state()
        logger.info("Rebuilt state: %d tasks found.", len(self.gid_index.tasks))

    def _to_relative(self, path: Path) -> str:
        return path.relative_to(self.vault_path).as_posix()

    # ------------------------------------------------------------------
    # Phase 1: load
    # ------------------------------------------------------------------

    def _get_projects_to_export(self) -> Tuple[List[Dict], Set[str]]:
        """Return the selected projects and the GIDs of all projects."""
        projects = self.api.get_projects()
        if self.include_archived:
            projects += [
                {**p, "archived": True} for p in self.api.get_projects(archived=True)
            ]
        known = {p["gid"] for p in projects}

        if self.settings.project_filter:
            needle = self.settings.project_filter.lower()
            selected = [p for p in projects if p.get("name", "").lower() == needle]
            if not selected:
                raise ConfigurationError(
                    f"No project found matching --project: {self.settings.project_filter}"
                )
            logger.info("Project filter active: only '%s'.", self.settings.project_filter)
            return selected, known
        return projects, known

    def _load_projects(self, selected: List[Dict]) -> Dict[str, Project]:
        loaded: Dict[str, Project] = {}
        for number, data in enumerate(selected, start=1):
            name = data.get("name") or "Untitled"
            logger.info("Loading project %d/%d: %s", number, len(selected), name)
            try:
                folder = self._project_folder(data)
                tasks = self.api.get_project_tasks(data["gid"])
                sections = self.api.get_project_sections(data["gid"])
                statuses = self._load_statuses(data["gid"], name)
                loaded[data["gid"]] = Project(
                    data=data,
                    folder=folder,
                    tasks=tasks,
                    sections=sections,
                    status=max(
                        statuses, key=lambda u: u.get("created_at") or "", default=None
                    ),
                    statuses=statuses,
                )
                self.people.collect(data)
                for task in tasks:
                    self.people.collect(task)
            except AsanaAuthError:
                raise
            except Exception as exc:
                logger.error("Failed to load project %s: %s", name, exc)
                self.run_log.count("projects_failed")
                self.run_log.failure(data["gid"], name, name, "project", exc)
        return loaded

    def _load_statuses(self, project_id: str, name: str) -> List[Dict]:
        try:
            return self.api.get_status_updates(project_id)
        except AsanaAuthError:
            raise
        except AsanaApiError as exc:
            if exc.status not in _STATUS_UNAVAILABLE:
                self.run_log.failure(project_id, name, name, "status_update", exc)
            return []

    def _load_my_tasks(self) -> Optional[Project]:
        """Return the user's tasks that belong to no project."""
        if self.settings.project_filter:
            return None
        try:
            tasks = [t for t in self.api.get_my_tasks() if not t.get("projects")]
        except AsanaAuthError:
            raise
        except AsanaApiError as exc:
            self.run_log.failure(MY_TASKS_GID, "My Tasks", MY_TASKS_FOLDER, "project", exc)
            return None
        if not tasks and MY_TASKS_GID not in self.state.project_folders():
            return None
        self.state.set_project_folder(MY_TASKS_GID, MY_TASKS_FOLDER)
        return Project(
            data={"gid": MY_TASKS_GID, "name": MY_TASKS_FOLDER},
            folder=MY_TASKS_FOLDER,
            tasks=tasks,
        )

    def _project_folder(self, project: Dict) -> str:
        """Return the stable folder of a project, unique across projects."""
        project_id = project["gid"]
        folders = self.state.project_folders()
        prefix = f"{ARCHIVE_DIR}/Projects/" if project.get("archived") else ""
        current = folders.get(project_id)
        if current and current.startswith(f"{ARCHIVE_DIR}/") == bool(prefix):
            return current
        # The project was archived or reactivated in Asana
        has_folder = bool(current) and (self.vault_path / current).is_dir()

        base = sanitize_filename(project.get("name") or "") or "untitled"
        taken = {f.casefold() for gid, f in folders.items() if gid != project_id}
        own = (TEMPLATE_DIR,) if self.profile.start_page else ()
        reserved = {
            n.casefold() for n in (*SKIP_DIRS, *own, MY_TASKS_FOLDER, "attachments")
        }
        candidate, counter = base, 0
        while candidate.casefold() in reserved or (prefix + candidate).casefold() in taken:
            counter += 1
            candidate = f"{base}_{counter}"
        folder = prefix + candidate
        if has_folder:
            return move_project_folder(
                self.writer, self.state, self.profile, project_id, current, folder
            )
        self.state.set_project_folder(project_id, folder)
        return folder

    # ------------------------------------------------------------------
    # Phase 2: tasks
    # ------------------------------------------------------------------

    def _export_all_tasks(self, projects: Dict[str, Project]) -> None:
        parents = {
            t.get("gid")
            for p in projects.values()
            for t in p.tasks
            if not t.get("parent") and self._is_wanted(t)
        }
        jobs: List[Tuple[Dict, Project]] = []
        for project in projects.values():
            for task in project.tasks:
                # Embedded in an exported parent; otherwise it gets its own file
                if (task.get("parent") or {}).get("gid") in parents:
                    continue
                if self._primary_project(task, project, projects) == project.gid:
                    jobs.append((task, project))

        if self.profile.notes and self.settings.dry_run:
            for task, project in jobs:
                if not self._is_wanted(task):
                    continue
                kinds = self._classified.setdefault(project.name, {TASK: [], NOTE: []})
                kinds[self._kind(task, project)].append(task.get("name") or "Untitled")

        executor = ThreadPoolExecutor(max_workers=self.settings.max_workers)
        try:
            futures = [executor.submit(self._export_one, *job) for job in jobs]
            for number, future in enumerate(as_completed(futures), start=1):
                future.result()
                self.writer.save_state_if_due()
                if number % _PROGRESS_EVERY == 0 or number == len(jobs):
                    logger.info("Tasks %d/%d", number, len(jobs))
        finally:
            # On interrupt or abort: drop queued tasks, let running ones finish
            executor.shutdown(wait=True, cancel_futures=True)
        self._stats["projects_exported"] = len(projects)
        self.writer.save_state()

    def _kind(self, task: Dict, project: Project) -> str:
        if not self.profile.notes:
            return TASK
        return classify(
            task,
            (project.name, Path(project.folder).name),
            self.settings.note_projects,
            self.settings.task_projects,
            self.settings.note_min_chars,
        )

    def _primary_project(
        self, task: Dict, current: Project, projects: Dict[str, Project]
    ) -> str:
        """The task's file lives in its first project that is being exported."""
        if self.settings.project_filter:
            return current.gid
        for member in task.get("projects") or []:
            if member.get("gid") in projects:
                return member["gid"]
        return current.gid

    def _is_wanted(self, task: Dict) -> bool:
        # The completed filter only keeps new tasks out; exported ones stay current
        return bool(self.state.get_task_record(task.get("gid"))) or (
            self._should_include_completed(task)
        )

    def _export_one(self, task: Dict, project: Project) -> None:
        if not self._is_wanted(task):
            logger.debug("Skipping completed task %s.", task.get("gid"))
            self.run_log.count("tasks_skipped_completed")
            return
        self.export_task(task, project)

    def export_task(self, task: Dict, project: Project) -> bool:
        """Export one task to its markdown file.

        Returns:
            ``True`` on success.  Failures are recorded for the report.

        Raises:
            AsanaAuthError: If Asana rejects the token.
        """
        task_id = task.get("gid")
        stage = "write"
        try:
            record = self.state.get_task_record(task_id)
            file_path = self._resolve_task_path(task_id, record)
            file_path, must_rewrite = self._place(task, record, file_path, project)
            # The task list already has modified_at: no detail request needed
            if file_path and not must_rewrite and not self._should_update_remote(
                record, task.get("modified_at")
            ):
                return self._skip_unchanged(task_id, project)
            if self.settings.dry_run:
                return self._plan(task, record, file_path)

            stage = "task_details"
            full_task = self.api.get_task_details(task_id)
            if not full_task:
                raise AsanaApiError("task no longer exists", f"tasks/{task_id}", 404)
            modified_at = full_task.get("modified_at")
            if file_path and not must_rewrite and not self._should_update_remote(
                record, modified_at
            ):
                return self._skip_unchanged(task_id, project)

            stage = "write"
            existing = file_path
            file_path, should_skip = self._handle_conflicts(task, file_path, record)
            if should_skip:
                self._skip_local(task_id, existing, modified_at, project)
                return True

            stage = "subtasks"
            subtasks = self._fetch_subtasks_recursive(task_id, depth=1)
            stage = "stories"
            stories, history = self._collect_stories(task_id)
            subtask_stories = {
                sub["gid"]: self._collect_stories(sub["gid"])[0]
                for subs in subtasks.values()
                for sub in subs
            }

            stage = "attachment"
            errors: List[AsanaApiError] = []
            folder = self.vault_path / project.folder
            self.writer.make_folder(folder)
            self._list_attachments(full_task, errors)
            downloaded = self._download_attachments(full_task, folder, errors)
            subtask_attachments = {}
            for sub in [s for subs in subtasks.values() for s in subs]:
                self._list_attachments(sub, errors)
                files = self._download_attachments(sub, folder, errors)
                if files:
                    subtask_attachments[sub.get("gid", "")] = files

            stage = "write"
            data_path = f"{DATA_DIR}/{task_id}.json"
            raw = {
                "task": full_task,
                "subtasks": subtasks,
                "stories": stories,
                "history": history,
                "subtask_stories": subtask_stories,
            }
            if not self.profile.people:
                self._collect_people(full_task, subtasks, stories, subtask_stories)
                raw = without_people({**raw, "history": []})
            self.writer.write(
                self.vault_path / data_path,
                json.dumps(raw, indent=2, ensure_ascii=False, sort_keys=True),
            )
            markdown = self.formatter.format_task_markdown(
                scope_to_project(full_task, project.gid),
                project.name,
                downloaded_attachments=downloaded,
                subtasks=subtasks.get(task_id, []),
                nested_subtasks=subtasks,
                stories=stories,
                subtask_attachments=subtask_attachments,
                frontmatter=self.settings.frontmatter,
                history=history,
                subtask_depth=self.settings.subtask_depth,
                subtask_stories=subtask_stories,
                data_path=data_path,
                kind=self._kind(full_task, project),
            )
            if file_path is None:
                file_path = self._default_path(task, folder)
            if self.profile.zones:
                markdown = self._keep_local_parts(markdown, existing)
            if existing and file_path == existing:
                self._backup_local_edits(existing, record, markdown)
            self.writer.write(file_path, markdown)

            # Without a remote timestamp the next run exports the task again
            exported_modified_at = None if errors else modified_at
            if existing and file_path != existing:
                self._record_conflict(
                    task_id, record, existing, file_path, exported_modified_at, project
                )
            else:
                self.state.mark_task_exported(
                    task_id,
                    self._to_relative(file_path),
                    asana_modified_at=exported_modified_at,
                    content_hash=content_hash(self.profile.hashable(markdown)),
                    project_gid=project.gid,
                )
            self.run_log.count("tasks_new" if record is None else "tasks_updated")
            if errors:
                self.run_log.count("tasks_failed")
                for error in errors:
                    self._task_failure(task, project, "attachment", error)
                return False
            logger.info("Exported task: %s", task.get("name", "Untitled"))
            return True

        except AsanaAuthError:
            raise
        except Exception as exc:
            logger.error("Failed to export task %s (%s): %s", task_id, stage, exc)
            self.run_log.count("tasks_failed")
            self._task_failure(task, project, stage, exc)
            return False

    def _collect_people(self, task: Dict, subtasks: Dict, stories, subtask_stories) -> None:
        items = [task, *(s for subs in subtasks.values() for s in subs), *stories]
        items += [s for entries in subtask_stories.values() for s in entries]
        for item in items:
            self.people.collect(item)

    def _skip_local(
        self, task_id: str, path: Path, modified_at: Optional[str], project: Project
    ) -> None:
        """Leave a locally edited file alone and say so in the report."""
        self.run_log.count("tasks_skipped_conflict")
        if self.profile.zones:
            return
        relative = self._to_relative(path)
        # Also known without a record, so that links and archive find the file
        self.state.update_task(task_id, file=relative, project_gid=project.gid)
        self.run_log.add(
            "skipped_local",
            {"gid": task_id, "file": relative, "modified_at": modified_at},
        )

    def _backup_local_edits(
        self, path: Path, record: Optional[Dict], markdown: str
    ) -> None:
        """Save a copy before local edits are replaced.

        Without a stored hash (rebuilt state) any difference may be an edit.
        """
        if (record or {}).get("content_hash"):
            if not self._is_local_modified(path, record):
                return
        elif path.read_bytes() == markdown.encode("utf-8"):
            return
        backup = self.writer.backup(path)
        if backup:
            logger.warning("Local edits in %s replaced, copy in %s.", path, backup)
            self.run_log.add(
                "overwritten",
                {"file": self._to_relative(path), "backup": self._to_relative(backup)},
            )

    def _task_failure(
        self, task: Dict, project: Project, stage: str, error: Exception
    ) -> None:
        self.run_log.failure(
            task.get("gid"), task.get("name", ""), project.name, stage, error
        )

    def _place(
        self,
        task: Dict,
        record: Optional[Dict],
        file_path: Optional[Path],
        project: Project,
    ) -> Tuple[Optional[Path], bool]:
        """Move an existing file to where it belongs now.

        Returns the (new) path and whether the content must be rewritten.
        """
        task_id = task["gid"]
        folder = self.vault_path / project.folder
        self._drop_reference(task_id, project)
        if not record or not file_path:
            return file_path, False

        archived = record.get("archived")
        if archived == COMPLETED and task.get("completed"):
            return file_path, False
        old_project = record.get("project_gid")
        old_folder = self.state.project_folders().get(old_project)
        changed_project = (
            not self.settings.project_filter
            and old_project not in (None, project.gid)
            and old_folder is not None
            # Files the user sorted elsewhere stay where they are
            and file_path.parent == self.vault_path / old_folder
        )
        if not (archived or changed_project):
            return file_path, False

        source = self._to_relative(file_path)
        target = self.writer.move(file_path, folder)
        if target is None:  # dry run
            return file_path, bool(archived)
        self.state.update_task(
            task_id,
            file=self._to_relative(target),
            archived=None,
            project_gid=project.gid,
        )
        self.run_log.add(
            "moved",
            {
                "reason": "restored" if archived else "project changed",
                "from": source,
                "to": self._to_relative(target),
            },
        )
        # A restored file may still say "removed" in its frontmatter
        return target, bool(archived)

    def _drop_reference(self, task_id: str, project: Project) -> None:
        """Remove the stub of a project that now holds the task itself."""
        stored = self.state.get_reference_path(task_id, project.gid)
        if not stored or self.settings.dry_run:
            return
        path = self.vault_path / stored
        if path.is_file():
            expected = self.state.get_reference_hash(task_id, project.gid)
            untouched = self.profile.zones or expected == content_hash(
                path.read_text(encoding="utf-8", errors="replace")
            )
            if untouched:
                self.writer.remove(path)
            else:
                self.writer.move(
                    path, self.vault_path / ARCHIVE_DIR / "Edited references"
                )
        self.state.remove_reference(task_id, project.gid)

    def _plan(
        self, task: Dict, record: Optional[Dict], file_path: Optional[Path]
    ) -> bool:
        """Dry run: only note what would happen."""
        if record and file_path:
            self.run_log.add("planned_update", self._to_relative(file_path))
            self.run_log.count("tasks_updated")
        else:
            self.run_log.add("planned_new", task.get("name", "Untitled"))
            self.run_log.count("tasks_new")
        return True

    def _skip_unchanged(self, task_id: str, project: Project) -> bool:
        logger.debug("Task %s unchanged, skipping.", task_id)
        record = self.state.get_task_record(task_id) or {}
        if not record.get("archived"):
            self.state.update_task(task_id, project_gid=project.gid)
        self.run_log.count("tasks_unchanged")
        return True

    def _record_conflict(
        self,
        task_id: str,
        record: Optional[Dict],
        original: Path,
        copy: Path,
        modified_at: Optional[str],
        project: Project,
    ) -> None:
        """Keep tracking the original; remember that this version was copied."""
        self.state.mark_task_exported(
            task_id,
            self._to_relative(original),
            asana_modified_at=modified_at,
            content_hash=(record or {}).get("content_hash"),
            project_gid=project.gid,
        )
        conflict = {
            "task_gid": task_id,
            "file": self._to_relative(original),
            "copy": self._to_relative(copy),
            "at": datetime.now().isoformat(timespec="seconds"),
        }
        self.state.add_conflict(conflict)
        self.run_log.add("conflicts", conflict)

    def _collect_stories(self, task_id: str) -> Tuple[List[Dict], List[Dict]]:
        """Return comments/attachment events and the remaining history."""
        stories = self.api.get_task_stories(task_id, self.settings.include_history)
        return (
            [s for s in stories if story_kind(s)],
            [s for s in stories if not story_kind(s)],
        )

    def _fetch_subtasks_recursive(
        self, task_id: str, depth: int
    ) -> Dict[str, List[Dict]]:
        """Return ``{task_gid: [subtasks]}`` down to ``subtask_depth`` levels."""
        if self.settings.subtask_depth < 1:
            return {}
        subtasks = self.api.get_task_subtasks(task_id)
        result: Dict[str, List[Dict]] = {task_id: subtasks}
        if depth < self.settings.subtask_depth:
            for sub in subtasks:
                if sub.get("gid") and sub.get("num_subtasks", 0) > 0:
                    result.update(self._fetch_subtasks_recursive(sub["gid"], depth + 1))
        return result

    # ------------------------------------------------------------------
    # Attachments
    # ------------------------------------------------------------------

    def _list_attachments(self, task: Dict, errors: List[AsanaApiError]) -> None:
        """Fill in the attachments of *task*; failures are collected."""
        try:
            task["attachments"] = self.api.get_task_attachments(task["gid"])
        except AsanaAuthError:
            raise
        except AsanaApiError as exc:
            logger.error("Could not list attachments: %s", exc)
            errors.append(exc)
            return
        task["num_attachments"] = len(task["attachments"])

    def _download_attachments(
        self, task: Dict, folder: Path, errors: List[AsanaApiError]
    ) -> List[Dict[str, str]]:
        downloaded = []
        for attachment in task.get("attachments") or []:
            try:
                path = self._resolve_attachment(attachment, folder)
            except AsanaAuthError:
                raise
            except AsanaApiError as exc:
                logger.error("Attachment download failed: %s", exc)
                errors.append(exc)
                continue
            name = attachment.get("name", "attachment")
            if isinstance(path, ExternalLink):
                downloaded.append({"name": path.name, "url": path.url, "host": path.host})
            elif path:
                downloaded.append({"name": name, "path": path})
        return downloaded

    def _resolve_attachment(
        self, attachment: Dict, folder: Path
    ) -> Union[str, ExternalLink, None]:
        """Return the vault-relative path of an attachment, downloading it if needed.

        Files hosted outside Asana come back as ``ExternalLink``.
        """
        attachment_id = attachment.get("gid")
        if not attachment_id:
            return None
        with self._lock:
            lock = self._attachment_locks.setdefault(attachment_id, threading.Lock())

        with lock:
            cached = self.state.get_attachment_path(attachment_id)
            if cached and (self.vault_path / cached).is_file():
                self.run_log.count("attachments_skipped")
                return cached
            file_path = self.api.download_attachment(
                attachment, folder, self.paths.allocate
            )
            if not file_path:
                return None
            if isinstance(file_path, ExternalLink):
                self.run_log.count("attachments_linked")
                self.state.mark_attachment_linked(attachment_id)
                return file_path
            relative = self._to_relative(file_path)
            self.state.mark_attachment_downloaded(attachment_id, relative)
        self.run_log.count("attachments_downloaded")
        return relative

    # ------------------------------------------------------------------
    # Files and conflicts
    # ------------------------------------------------------------------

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

    def _default_path(self, task: Dict, folder: Path) -> Path:
        clean = readable_filename if self.profile.readable_names else sanitize_filename
        filename = clean(task.get("name") or "") or "untitled"
        return self.paths.allocate(folder / f"{filename}.md")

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
        self, record: Optional[Dict], remote_modified_at: Optional[str]
    ) -> bool:
        """Return True when the remote task changed or was never exported."""
        if self.settings.full_resync or not record:
            return True
        last_remote = record.get("asana_modified_at")
        return not last_remote or last_remote != remote_modified_at

    def _handle_conflicts(
        self, task: Dict, file_path: Optional[Path], record: Optional[Dict]
    ) -> Tuple[Optional[Path], bool]:
        if file_path and (
            self._is_local_modified(file_path, record)
            # The user's file is only replaced if it is known to be untouched
            or (not self.profile.zones and not (record or {}).get("content_hash"))
        ):
            if self.conflict_policy == "skip":
                logger.info("Local edits in %s; skipping due to policy.", task.get("name"))
                return file_path, True
            if self.conflict_policy == "copy":
                return self._conflict_copy_path(file_path), False
        return file_path, False

    def _is_local_modified(self, file_path: Path, record: Optional[Dict]) -> bool:
        expected = (record or {}).get("content_hash")
        if not expected:
            return False
        try:
            text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return True
        return content_hash(self.profile.hashable(text)) != expected

    def _conflict_copy_path(self, file_path: Path) -> Path:
        timestamp = datetime.now().strftime("%Y-%m-%d %H%M")
        name = f"{file_path.stem} (Asana-Konflikt {timestamp}){file_path.suffix}"
        return self.paths.allocate(file_path.parent / name)

    # ------------------------------------------------------------------
    # Phase 4: references and project files
    # ------------------------------------------------------------------

    def _write_project_files(self, projects: Dict[str, Project]) -> List[Path]:
        """Returns the project pages created for the user in this run."""
        new_pages: List[Path] = []
        for project in projects.values():
            folder = self.vault_path / project.folder
            self.writer.make_folder(folder)
            paths: Dict[str, str] = {}
            listed: List[Dict] = []
            for task in project.tasks:
                path = self._index_target(task, project, projects)
                if path:
                    paths[task["gid"]] = path
                    # Also list subtasks that have their own file
                    listed.append(
                        {**scope_to_project(task, project.gid), "parent": None}
                    )
                elif not task.get("parent"):
                    listed.append(scope_to_project(task, project.gid))

            if project.gid != MY_TASKS_GID:
                self._write_project_page(project, folder, new_pages)
            if self.profile.project_index:
                index_path = folder / "INDEX.md"
                index = self.formatter.format_project_index(
                    project.name, listed, project.sections, paths
                )
                self.writer.write(index_path, self._keep_local_parts(index, index_path))
        self.writer.save_state()
        return new_pages

    def _write_project_page(
        self, project: Project, folder: Path, new_pages: List[Path]
    ) -> None:
        readme = folder / "README.md"
        if self.profile.boards:
            board = folder / BOARD_FILENAME
            if not board.exists():
                sections = [real_section(s.get("name")) for s in project.sections]
                self.writer.write(
                    board,
                    board_base(
                        sections,
                        self._card_properties(project),
                        self.settings.hold_sections,
                    ),
                )
        if not self.profile.project_readme_once:
            self.writer.write(
                readme,
                self.formatter.format_project_readme(project.data, project.status),
            )
        elif not readme.exists():
            self.writer.write(
                readme,
                self.formatter.format_migrate_readme(
                    project.data,
                    project.statuses,
                    self._to_relative(folder / BOARD_FILENAME),
                    overview=summarize(project, self.settings.hold_sections),
                ),
            )
            new_pages.append(readme)

    def _card_properties(self, project: Project) -> Set[str]:
        """The properties worth showing on the project's cards."""
        found: Set[str] = set()
        for task in project.tasks:
            if task.get("completed"):  # the board shows open tasks only
                continue
            if task.get("due_on") or task.get("due_at"):
                found.add("due")
            if task.get("start_on") or task.get("start_at"):
                found.add("start")
            if task.get("tags"):
                found.add("tags")
            if task.get("num_subtasks") and self.settings.subtask_depth > 0:
                found.add("subtasks")
            if main_link(rich_text(task.get("html_notes"), task.get("notes"), False)):
                found.add("link")
        return found

    # ------------------------------------------------------------------
    # Wikilinks and start page (migration)
    # ------------------------------------------------------------------

    def _link_target(self, kind: str, gid: str) -> Optional[Tuple[str, str]]:
        if kind == PROJECT_LINK:
            folder = self.state.project_folders().get(gid)
            page = self.vault_path / folder / "README.md" if folder else None
            if not (page and page.is_file()):
                return None
            return self._to_relative(page), Path(folder).name
        stored = self.state.get_task_path(gid)
        if not stored or not (self.vault_path / stored).is_file():
            return None
        return stored, Path(stored).stem

    def _link_pass(self, projects: Dict[str, Project], new_pages: List[Path]) -> None:
        """Turn Asana links into wikilinks once all targets exist.

        Covers every task file that is still as exported, so that links to
        tasks exported later are picked up.  Edited files are not touched.
        """
        for path in new_pages:
            self._link_file(path)
        for task_id in self.state.task_ids():
            record = self.state.get_task_record(task_id) or {}
            path = self.vault_path / record.get("file", "")
            if not path.is_file() or not record.get("content_hash"):
                continue
            if self._is_local_modified(path, record):
                continue
            changed = self._link_file(path)
            if changed:
                self.state.update_task(
                    task_id, content_hash=content_hash(self.profile.hashable(changed))
                )
        self.writer.save_state()

    def _link_file(self, path: Path) -> Optional[str]:
        """Returns the new content if the file changed."""
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            return None
        changed = rewrite_links(self._follow_moves(text), self._link_target)
        if changed == text:
            return None
        self.writer.write(path, changed)
        return changed

    def _follow_moves(self, text: str) -> str:
        """Point wikilinks at files the exporter has moved in this run."""
        for item in self.run_log.events["moved"] + self.run_log.events["archived"]:
            old, new = item.get("from", ""), item.get("to", "")
            if not (old.endswith(".md") and new):
                continue
            for end in ("|", "]]", "\\|"):
                text = text.replace(f"[[{old[:-3]}{end}", f"[[{new[:-3]}{end}")
        return text

    def _create_start_page(self) -> None:
        path = self.vault_path / START_FILENAME
        if not path.exists():
            self.writer.write(path, start_page())

    def _report_foreign_people(self, projects: Dict[str, Project]) -> None:
        names = self.people.foreign()
        for name in names:
            self.run_log.add("foreign_people", name)
        if names:
            logger.warning("Persons who are not one of your accounts: %s", ", ".join(names))

    def _index_target(
        self, task: Dict, project: Project, projects: Dict[str, Project]
    ) -> Optional[str]:
        """Return the file the project index should link for *task*."""
        record = self.state.get_task_record(task.get("gid"))
        main = (record or {}).get("file")
        if main and not (self.vault_path / main).is_file():
            main = None
        primary_id = self._primary_project(task, project, projects)
        if primary_id == project.gid:
            return main
        if not (main or self._should_include_completed(task)):
            return None
        try:
            return self._write_reference_file(task, project, projects[primary_id], main)
        except Exception as exc:
            logger.error("Failed to create reference for %s: %s", task.get("gid"), exc)
            self._task_failure(task, project, "reference", exc)
            return None

    def _write_reference_file(
        self,
        task: Dict,
        project: Project,
        primary: Project,
        main_path: Optional[str],
    ) -> Optional[str]:
        """Create or refresh the stub in *project*; returns its path."""
        if self.settings.dry_run:
            return None
        task_id = task.get("gid", "")
        content = self.formatter.format_reference_file(
            scope_to_project(task, project.gid), project.name, primary.name, project.gid, main_path
        )
        stored = self.state.get_reference_path(task_id, project.gid)
        path = self.vault_path / stored if stored else None
        if not (path and path.is_file()):
            path = self.gid_index.find_reference(task_id, project.gid)
        if path is None:
            path = self._default_path(task, self.vault_path / project.folder)
        if self.profile.zones:
            self.writer.write(path, self._keep_local_parts(content, path))
        else:
            self._write_user_stub(task_id, project.gid, path, content)
        relative = self._to_relative(path)
        self.state.set_reference_path(task_id, project.gid, relative)
        self.run_log.count("reference_files")
        return relative

    def _write_user_stub(
        self, task_id: str, project_id: str, path: Path, content: str
    ) -> None:
        """Refresh a stub only while the user has not touched it."""
        if path.is_file():
            current = path.read_text(encoding="utf-8", errors="replace")
            expected = self.state.get_reference_hash(task_id, project_id)
            if current != content and content_hash(current) != expected:
                return
        self.writer.write(path, content)
        self.state.set_reference_hash(task_id, project_id, content_hash(content))

    # ------------------------------------------------------------------
    # Summary and report
    # ------------------------------------------------------------------

    def _finalize_export(self, result: ExportResult) -> None:
        summary = self._build_summary(result)
        if self.settings.dry_run:
            self._print_plan()
        else:
            self._write_summary_files(summary)

        logger.info("=" * 60)
        logger.info(
            "Export complete! Exported %d projects in %s.",
            self._stats["projects_exported"],
            self._format_run_duration(),
        )
        logger.info("Vault location: %s", self.vault_path)
        self._log_diff_report()
        logger.info("=" * 60)
        logger.info(
            "Result: %s (%d failures).",
            result.value.upper(),
            len(self.run_log.events["failures"]),
        )

    def _build_summary(self, result: ExportResult) -> Dict:
        started = self._run_started_at or datetime.now(timezone.utc)
        now = datetime.now(timezone.utc)
        events = self.run_log.events
        failures = []
        for failure in events["failures"]:
            path = self.state.get_task_path(failure["gid"])
            if path and (self.vault_path / path).is_file():
                failure = {**failure, "file": path}
            failures.append(failure)
        status = (
            {"migration_status": self._migration_status}
            if self.profile.migration_status else {}
        )
        return {
            **status,
            "result": result.value,
            "failures": failures,
            "conflicts": events["conflicts"],
            "overwritten": events["overwritten"],
            "archived": events["archived"],
            "would_archive": events["would_archive"],
            "moved": events["moved"],
            "skipped_local": events["skipped_local"],
            "foreign_people": events["foreign_people"],
            "unknown_hold_sections": events["unknown_hold_sections"],
            "api": self.api.stats,
            "started_at": started.isoformat(),
            "finished_at": now.isoformat(),
            "duration_seconds": round((now - started).total_seconds(), 2),
            "stats": self._stats,
            "settings": {
                "include_completed": self.include_completed,
                "completed_within_days": self.settings.completed_within_days,
                "project_filter": self.settings.project_filter,
                "conflict_policy": self.conflict_policy,
                "mode": self.profile.name,
                "max_workers": self.settings.max_workers,
            },
        }

    def _write_summary_files(self, summary: Dict) -> None:
        reports = self.vault_path / "_Reports"
        history = reports / "history"
        report = self.formatter.format_export_report(summary)
        try:
            self.writer.write(
                self.vault_path / ".asana_export_summary.json",
                json.dumps(summary, indent=2),
            )
            self.writer.write(reports / "Export-Report.md", report)
            self.writer.write(
                self.paths.allocate(
                    history / f"Export-Report-{datetime.now():%Y%m%d-%H%M%S}.md"
                ),
                report,
            )
            old = sorted(history.glob("Export-Report-*.md"), key=lambda p: p.stat().st_mtime_ns)
            for path in old[:-_REPORT_HISTORY]:
                safe_delete(path, dry_run=False, expendable=True)
        except OSError as exc:
            logger.error("Could not write the report: %s", exc)

    def _print_plan(self) -> None:
        events = self.run_log.events
        print(f"Modus: {self.profile.name}")
        sections = (
            ("Neu", events["planned_new"]),
            ("Würde aktualisiert", events["planned_update"]),
            ("Würde archiviert", [i["from"] for i in events["would_archive"]]),
        )
        for title, items in sections:
            print(f"\n{title} ({len(items)}):")
            for item in items:
                print(f"  - {item}")
        if self._classified:
            print("\nEinstufung je Projekt:")
        for project, kinds in sorted(self._classified.items()):
            print(f"\n{project}")
            for kind, label in ((TASK, "Tasks"), (NOTE, "Notizen")):
                names = ", ".join(sorted(kinds[kind]))
                print(f"  {label} ({len(kinds[kind])}): {names}")
        if events["foreign_people"]:
            print(f"\nFremde Personen: {', '.join(events['foreign_people'])}")
        if events["unknown_hold_sections"]:
            names = ", ".join(events["unknown_hold_sections"])
            print(f"\nWarnung, hold_sections in keinem Projekt gefunden: {names}")
        if any(names for _, names in self._sections):
            print(
                "\nAbschnitte für .asana2obsidian.toml (zurückgestellte durch Entfernen "
                "des '#' wählen):\n"
            )
            print(toml_block(self._sections))

    def _log_diff_report(self) -> None:
        stats = self._stats
        logger.info(
            "  Tasks new: %d | updated: %d | unchanged: %d",
            stats["tasks_new"], stats["tasks_updated"], stats["tasks_unchanged"],
        )
        logger.info(
            "  Skipped completed: %d | skipped conflicts: %d | failed: %d",
            stats["tasks_skipped_completed"],
            stats["tasks_skipped_conflict"],
            stats["tasks_failed"],
        )
        logger.info(
            "  Attachments downloaded: %d | reused: %d | references: %d",
            stats["attachments_downloaded"],
            stats["attachments_skipped"],
            stats["reference_files"],
        )
        events = self.run_log.events
        logger.info(
            "  Archived: %d | would archive: %d | moved: %d",
            len(events["archived"]), len(events["would_archive"]), len(events["moved"]),
        )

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

    # ------------------------------------------------------------------
    # Filters and vault setup
    # ------------------------------------------------------------------

    def _should_include_completed(self, task: Dict) -> bool:
        if not task.get("completed", False):
            return True
        if self.settings.completed_within_days is not None:
            return self._completed_within_days(task.get("completed_at") or "")
        return self.include_completed

    def _completed_within_days(self, completed_at: str) -> bool:
        if not completed_at:
            return False
        try:
            parsed = datetime.fromisoformat(completed_at.replace("Z", "+00:00"))
        except ValueError:
            return False
        delta = datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)
        return delta.days <= self.settings.completed_within_days

    def _create_user_files(self) -> None:
        """The bases and the template of a migrated vault, each created once."""
        for name, content in (
            (PROJECTS_FILENAME, projects_base()),
            (TASK_TEMPLATE_PATH, TASK_TEMPLATE),
        ):
            if not (self.vault_path / name).exists():
                self.writer.write(self.vault_path / name, content)

    def _create_overview(self) -> None:
        path = self.vault_path / OVERVIEW_FILENAME
        if not path.exists():
            base = (
                migrate_overview_base(self.settings.hold_sections)
                if self.profile.boards else overview_base()
            )
            self.writer.write(path, base)

    def _create_gitignore(self) -> None:
        """Ensure the vault has the exporter .gitignore entries."""
        path = self.vault_path / ".gitignore"
        if not path.exists():
            self.writer.write(path, _GITIGNORE)
            return
        existing = path.read_text(encoding="utf-8")
        if "# Asana Obsidian Export" in existing:
            return
        separator = "\n" if existing.endswith("\n") else "\n\n"
        self.writer.write(path, existing + separator + _GITIGNORE)
