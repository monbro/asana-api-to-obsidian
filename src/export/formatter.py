"""
Markdown formatting for Asana tasks and project artefacts.

``MarkdownFormatter`` is **stateless** — it accepts plain Python dicts and
returns strings.  It never calls the API, reads files, or writes to disk.
All data (subtasks, stories, downloaded attachment paths) must be fetched
by the caller and passed in.

This makes the formatter completely testable without any mocks.
"""

import logging
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.api.client import story_kind
from src.config import SUBTASK_FETCH_DEPTH
from src.export.frontmatter import (
    build_migrate_frontmatter,
    build_task_frontmatter,
    render_frontmatter,
    without_empty,
)
from src.export.html_markdown import rich_text
from src.export import migration_status
from src.export.project_summary import ProjectSummary
from src.export.links import LINK_PROPERTIES, main_link
from src.export.mode import MIRROR, ExportProfile
from src.export.zones import ENHANCER_ZONE, USER_ZONE
from src.utils.files import sanitize_filename

logger = logging.getLogger(__name__)

_IMAGE_SUFFIXES = frozenset({".avif", ".bmp", ".gif", ".jpg", ".jpeg", ".png", ".svg", ".webp"})


def is_image(path: str) -> bool:
    return Path(path).suffix.lower() in _IMAGE_SUFFIXES


def scope_to_project(task: Dict[str, Any], project_gid: str) -> Dict[str, Any]:
    """Put the membership of *project_gid* first: its section is the one shown.

    A task has one section per project it belongs to.
    """
    memberships = task.get("memberships") or []
    own = [m for m in memberships if (m.get("project") or {}).get("gid") == project_gid]
    if not own:
        return task
    return {**task, "memberships": own + [m for m in memberships if m not in own]}


class MarkdownFormatter:
    """Convert Asana task dicts into Obsidian-compatible markdown strings.

    All methods are pure: same inputs always produce the same output.
    """

    def __init__(self, profile: Optional[ExportProfile] = None) -> None:
        self.profile = profile or ExportProfile.for_mode(MIRROR)

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def format_task_markdown(
        self,
        task: Dict[str, Any],
        project_name: str,
        downloaded_attachments: Optional[List[Dict[str, str]]] = None,
        subtasks: Optional[List[Dict]] = None,
        nested_subtasks: Optional[Dict[str, List[Dict]]] = None,
        stories: Optional[List[Dict]] = None,
        subtask_attachments: Optional[Dict[str, List[Dict[str, str]]]] = None,
        frontmatter: bool = True,
        history: Optional[List[Dict]] = None,
        subtask_depth: int = SUBTASK_FETCH_DEPTH,
        subtask_stories: Optional[Dict[str, List[Dict]]] = None,
        data_path: Optional[str] = None,
        kind: str = "task",
    ) -> str:
        """Format a full task as Obsidian markdown.

        Only what is worth reading goes into the file; the complete Asana data
        is stored separately (*data_path*).

        Args:
            task:                    Full Asana task dict.
            project_name:            Human-readable project name.
            downloaded_attachments:  ``{"name", "path"}`` for downloaded files,
                                     ``{"name", "url", "host"}`` for links.
            subtasks:                Direct subtasks.
            nested_subtasks:         Subtask GID → its subtasks.
            stories:                 Comments and attachment events.
            subtask_attachments:     Subtask GID → attachment dicts.
            subtask_stories:         Subtask GID → comments.
            data_path:               Vault-relative file with the raw data.

        Returns:
            Complete markdown string ready to write to disk.
        """
        subtasks = subtasks or []
        nested_subtasks = nested_subtasks or {}

        profile = self.profile
        blocks = [f"# {task.get('name', 'Untitled')}"]
        if profile.status_line:
            blocks.append(self._status_line(task))
        description = self._rich_text(task.get("html_notes"), task.get("notes"))
        if description:
            blocks.append(f"## Beschreibung\n\n{description}")
        fields = self._custom_field_lines(task.get("custom_fields"))
        if fields and not profile.flat_fields:
            blocks.append("## Felder\n\n" + "\n".join(fields))
        if downloaded_attachments:
            lines = [self._attachment_line(a) for a in downloaded_attachments]
            blocks.append("## Anhänge\n\n" + "\n".join(lines))
        if subtasks:
            lines = []
            for subtask in subtasks:
                sub_id = subtask.get("gid", "")
                lines += self.format_subtask_markdown(
                    subtask,
                    nested_subtasks.get(sub_id, []),
                    downloaded_attachments=(subtask_attachments or {}).get(sub_id),
                    nested_subtask_attachments=subtask_attachments,
                    subtask_map=nested_subtasks,
                    subtask_stories=subtask_stories,
                )
            blocks.append("## Unteraufgaben\n\n" + "\n".join(lines))
        blocks.append(self._depth_hint(subtasks, nested_subtasks, subtask_depth))
        comments = self._comment_blocks(stories or [])
        if comments:
            blocks.append("## Kommentare\n\n" + "\n\n".join(comments))
        if profile.people:  # system stories are about who did what
            blocks.append(self._history_block(history or []))
        if profile.details_block:
            blocks.append(self._details_block(task, project_name, data_path))

        head = ""
        if frontmatter:
            head = render_frontmatter(
                self._frontmatter(
                    task,
                    project_name,
                    kind,
                    cover=self._cover(downloaded_attachments),
                    link=main_link(description),
                    subtasks=subtasks,
                )
            )
        body = "\n\n".join(block for block in blocks if block)
        if not profile.zones:
            return f"{head}{body}\n"
        return f"{head}{body}\n\n{ENHANCER_ZONE}\n{USER_ZONE}"

    def _frontmatter(
        self,
        task: Dict[str, Any],
        project_name: str,
        kind: str,
        **extras: Any,
    ) -> Dict[str, Any]:
        """*extras* are the properties only a migrated vault has."""
        section = self._section_name(task)
        if not self.profile.flat_fields:
            return build_task_frontmatter(task, project_name, section, kind)
        return build_migrate_frontmatter(task, project_name, section, kind, **extras)

    @staticmethod
    def _cover(attachments: Optional[List[Dict[str, str]]]) -> Optional[str]:
        for attachment in attachments or []:
            if "path" in attachment and is_image(attachment["path"]):
                return f"[[{attachment['path']}]]"
        return None

    def _rich_text(self, html: Optional[str], plain: Optional[str]) -> str:
        return rich_text(html, plain, self.profile.people)

    def _history_block(self, history: List[Dict]) -> str:
        if not history:
            return ""
        lines = ["> [!note]- Verlauf"]
        for story in history:
            who = (story.get("created_by") or {}).get("name") or "Asana"
            text = " ".join((story.get("text") or "").split())
            lines.append(f"> - {self._date(story.get('created_at'))} {who}: {text}")
        return "\n".join(lines)

    def _depth_hint(
        self,
        subtasks: List[Dict],
        nested: Dict[str, List[Dict]],
        depth: int,
    ) -> str:
        """Link to Asana where subtasks below the fetched depth exist."""
        level = list(subtasks)
        for _ in range(depth - 1):
            level = [c for s in level for c in nested.get(s.get("gid", ""), [])]
        cut = [s for s in level if s.get("num_subtasks")]
        if not cut:
            return ""
        lines = ["## Weitere Unteraufgaben in Asana", ""]
        for sub in cut:
            url = sub.get("permalink_url") or f"https://app.asana.com/0/0/{sub.get('gid')}"
            lines.append(f"- [{self.link_text(sub.get('name'))}]({url})")
        return "\n".join(lines)

    @staticmethod
    def link_text(name: Optional[str]) -> str:
        """Return *name* usable as the display text of a link."""
        text = " ".join((name or "Untitled").split())
        return text.translate(str.maketrans("[]|", "()-"))

    def wikilink(self, path: str, name: Optional[str]) -> str:
        """Return a wikilink to the vault-relative markdown file *path*."""
        target = path[:-3] if path.endswith(".md") else path
        return f"[[{target}|{self.link_text(name)}]]"

    @staticmethod
    def _section_name(task: Dict[str, Any]) -> Optional[str]:
        memberships = task.get("memberships") or []
        if not memberships:
            return None
        return (memberships[0].get("section") or {}).get("name")

    def format_subtask_markdown(
        self,
        subtask: Dict[str, Any],
        nested_subtasks: Optional[List[Dict]] = None,
        downloaded_attachments: Optional[List[Dict[str, str]]] = None,
        nested_subtask_attachments: Optional[Dict[str, List[Dict[str, str]]]] = None,
        subtask_map: Optional[Dict[str, List[Dict]]] = None,
        subtask_stories: Optional[Dict[str, List[Dict]]] = None,
    ) -> List[str]:
        """Format one subtask as a checklist item with its content indented.

        Args:
            subtask:                     Subtask dict from Asana API.
            nested_subtasks:             Its subtasks, already fetched.
            downloaded_attachments:      Attachment dicts of this subtask.
            nested_subtask_attachments:  GID → attachment dicts, for deeper levels.
            subtask_map:                 GID → children, for deeper levels.
            subtask_stories:             GID → comments.

        Returns:
            List of markdown lines.
        """
        gid = subtask.get("gid", "")
        done = subtask.get("completed", False)
        tasks_plugin = self.profile.tasks_plugin
        parts = [f"- [{'x' if done else ' '}] {' '.join((subtask.get('name') or 'Untitled').split())}"]
        due = subtask.get("due_on") or subtask.get("due_at")
        if not tasks_plugin:
            if due:
                parts.append(f"📅 {self._date(due)}")
            assignee = (subtask.get("assignee") or {}).get("name")
            if assignee:
                parts.append(f"👤 {assignee}")
            if subtask.get("permalink_url"):
                parts.append(f"[↗]({subtask['permalink_url']})")

        children: List[str] = []
        if done and subtask.get("completed_at") and not tasks_plugin:
            by = (subtask.get("completed_by") or {}).get("name")
            children.append(
                f"Erledigt am {self._date(subtask['completed_at'])}"
                + (f" von {by}" if by else "")
            )
        description = self._rich_text(subtask.get("html_notes"), subtask.get("notes"))
        if description:
            children += description.split("\n")
        custom_fields = subtask.get("custom_fields")
        if not self.profile.people:
            custom_fields = [
                f for f in custom_fields or []
                if "people" not in (f.get("resource_subtype"), f.get("type"))
            ]
        children += self._custom_field_lines(custom_fields)
        children += [self._attachment_line(a) for a in downloaded_attachments or []]
        for block in self._comment_blocks((subtask_stories or {}).get(gid) or []):
            # The empty line keeps adjacent callouts apart
            children += ["", *block.split("\n")]
        for child in nested_subtasks or []:
            child_id = child.get("gid", "")
            children += self.format_subtask_markdown(
                child,
                (subtask_map or {}).get(child_id, []),
                downloaded_attachments=(nested_subtask_attachments or {}).get(child_id),
                nested_subtask_attachments=nested_subtask_attachments,
                subtask_map=subtask_map,
                subtask_stories=subtask_stories,
            )

        if tasks_plugin:
            # The plugin reads these signifiers at the end of the line
            for emoji, value in (
                ("🛫", subtask.get("start_on") or subtask.get("start_at")),
                ("📅", due),
                ("✅", done and subtask.get("completed_at")),
            ):
                if value:
                    parts.append(f"{emoji} {value[:10]}")
        separator = " " if tasks_plugin else " · "
        return [separator.join(parts)] + [f"    {line}".rstrip() for line in children]

    def format_reference_file(
        self,
        task: Dict[str, Any],
        current_project_name: str,
        primary_project_name: str,
        current_project_gid: str = "",
        main_path: Optional[str] = None,
    ) -> str:
        """Generate a cross-project reference stub markdown file.

        Args:
            task:                  Minimal task dict (must have ``"gid"`` and ``"name"``).
            current_project_name:  Project the reference lives in.
            primary_project_name:  Project where the full task file lives.

        Returns:
            Markdown string for the reference file.
        """
        task_name = task.get("name", "Untitled")

        if main_path:
            main_link = self.wikilink(main_path, primary_project_name)
        else:
            url = task.get("permalink_url") or f"https://app.asana.com/0/0/{task.get('gid')}"
            main_link = f"[{self.link_text(primary_project_name)} (nur in Asana)]({url})"

        data = self._frontmatter(task, current_project_name, "reference")
        for key in LINK_PROPERTIES:  # they belong to the main file
            data.pop(key, None)
        data["asana_project_gid"] = current_project_gid or None
        data["original_project"] = primary_project_name

        content = f"""{render_frontmatter(without_empty(data))}
# {task_name}

> [!info] Verweis auf eine Aufgabe in einem anderen Projekt
> Die vollständige Datei: {main_link}
"""
        if self.profile.status_line:
            content += f"\n{self._status_line(task)}\n"
        return content

    def format_project_index(
        self,
        project_name: str,
        tasks: List[Dict[str, Any]],
        sections: List[Dict[str, Any]],
        paths: Optional[Dict[str, str]] = None,
    ) -> str:
        """Generate INDEX.md content for a project.

        Only pending root tasks (no parent, not completed) are included.
        Tasks are grouped by the section order from *sections*.

        Args:
            project_name: Display name of the project.
            tasks:        All tasks in the project.
            sections:     Ordered section list from the Asana API.
            paths:        Task GID → vault-relative file.  Tasks without a file
                          are listed with a link to Asana.

        Returns:
            Markdown string for ``INDEX.md``.
        """
        section_map: Dict[str, list] = {}
        unassigned: list = []

        for task in tasks:
            if task.get("parent") or task.get("completed"):
                continue
            task_name = task.get("name", "Untitled")
            task_id = task.get("gid", "")
            memberships = task.get("memberships") or []
            section_name = None
            if memberships:
                section_info = (memberships[0].get("section") or {})
                section_name = section_info.get("name")

            if section_name:
                section_map.setdefault(section_name, []).append((task_name, task_id))
            else:
                unassigned.append((task_name, task_id))

        known = {section.get("name") for section in sections}
        for name in [n for n in section_map if n not in known]:
            unassigned.extend(section_map.pop(name))

        for key in section_map:
            section_map[key].sort(key=lambda x: x[0])
        unassigned.sort(key=lambda x: x[0])

        total_pending = sum(len(v) for v in section_map.values()) + len(unassigned)

        lines = [
            f"# {project_name} - Task Index",
            "",
            f"📊 **Pending Tasks**: {total_pending} ⏳",
            "",
        ]

        for section in sections:
            sec_name = section.get("name")
            if sec_name and section_map.get(sec_name):
                lines.append(f"## 📑 {sec_name}")
                lines.append("")
                for task_name, task_id in section_map[sec_name]:
                    lines.append(self._index_line(task_name, task_id, paths or {}))
                lines.append("")

        if unassigned:
            lines.append("## 📌 Unassigned")
            lines.append("")
            for task_name, task_id in unassigned:
                lines.append(self._index_line(task_name, task_id, paths or {}))
            lines.append("")

        return "\n".join(lines).rstrip("\n") + f"\n\n{ENHANCER_ZONE}"

    def _index_line(self, name: str, gid: str, paths: Dict[str, str]) -> str:
        if gid in paths:
            return f"- [ ] {self.wikilink(paths[gid], name)}"
        url = f"https://app.asana.com/0/0/{gid}"
        return f"- [ ] {self.link_text(name)} ([Asana]({url}))"

    def format_project_readme(
        self, project: Dict[str, Any], status: Optional[Dict[str, Any]] = None
    ) -> str:
        """Generate README.md content for a project folder.

        Args:
            project: Project dict (must have ``"name"``).
            status:  Latest status update, if any.

        Returns:
            Markdown string for ``README.md``.
        """
        name = project.get("name", "Untitled")
        data = {
            "asana_gid": str(project.get("gid") or "") or None,
            "type": "project",
            "title": name,
            "created": (project.get("created_at") or "")[:10] or None,
            "modified": (project.get("modified_at") or "")[:10] or None,
        }
        content = f"{render_frontmatter(without_empty(data))}\n# {name}\n\n"
        owner = (project.get("owner") or {}).get("name")
        if owner:
            content += f"**Owner**: {owner}\n\n"
        if project.get("notes"):
            content += f"{project['notes']}\n\n"
        if status:
            when = (status.get("created_at") or "")[:10]
            kind = status.get("status_type") or ""
            content += (
                f"## Status-Update ({when} {kind})\n\n"
                f"**{status.get('title') or ''}**\n\n{status.get('text') or ''}\n\n"
            )
        content += "📋 See **INDEX.md** for a complete task overview organized by status.\n"
        return content

    def format_migrate_readme(
        self,
        project: Dict[str, Any],
        statuses: List[Dict[str, Any]],
        board_path: str,
        overview: Optional[ProjectSummary] = None,
    ) -> str:
        """The project page of a migrated vault: written once, then the user's.

        Args:
            project:    Project dict.
            statuses:   All status updates.
            board_path: Vault-relative path of the project's ``.base`` file.
            overview:   State of the project at the time of the export.
        """
        name = project.get("name", "Untitled")
        data = {
            "asana_gid": str(project.get("gid") or "") or None,
            "type": "project",
            "title": name,
            "created": (project.get("created_at") or "")[:10] or None,
        }
        blocks = [f"# {name}", (project.get("notes") or "").strip()]
        if overview:
            data["projekt_status"] = overview.status
        if statuses:
            blocks.append("## Status-Updates")
        for status in sorted(
            statuses, key=lambda s: s.get("created_at") or "", reverse=True
        ):
            heading = " · ".join(
                part for part in (
                    (status.get("created_at") or "")[:10],
                    " ".join((status.get("title") or "").split()),
                    status.get("status_type"),
                ) if part
            )
            blocks.append(f"### {heading}")
            blocks.append((status.get("text") or "").strip())
        if overview and overview.sections:
            lines = [
                f"- {self.link_text(title) if title else 'ohne Abschnitt'}: {count}"
                f"{' (zurückgestellt)' if held else ''}"
                for title, count, held in overview.sections
            ]
            blocks.append("## Abschnitte\n\n" + "\n".join(lines))
        blocks.append(f"## Board\n\n![[{board_path}]]")
        body = "\n\n".join(block for block in blocks if block)
        data = without_empty(data)
        if overview:  # a count of zero is worth showing
            data["offene_tasks"] = overview.open_tasks
            data["abschnitte"] = overview.section_count
        return f"{render_frontmatter(data)}{body}\n"

    def format_export_report(self, summary: Dict[str, Any]) -> str:
        """Render the run summary as ``Export-Report.md``."""
        stats = summary.get("stats", {})
        api = summary.get("api", {})
        lines = [
            "# Export-Report",
            "",
            f"- **Ergebnis**: {str(summary.get('result', '')).upper()}",
            f"- **Modus**: {summary.get('settings', {}).get('mode', MIRROR)}",
            f"- **Zeitpunkt**: {summary.get('finished_at', '')}",
            f"- **Dauer**: {summary.get('duration_seconds', 0)} s",
            "",
            "## Zähler",
            "",
            "| Zähler | Anzahl |",
            "|---|---|",
        ]
        rows = [
            ("Neu", stats.get("tasks_new", 0)),
            ("Aktualisiert", stats.get("tasks_updated", 0)),
            ("Unverändert", stats.get("tasks_unchanged", 0)),
            (
                "Übersprungen",
                stats.get("tasks_skipped_completed", 0)
                + stats.get("tasks_skipped_conflict", 0),
            ),
            ("Archiviert", len(summary.get("archived", []))),
            ("Referenzen", stats.get("reference_files", 0)),
            ("Attachments geladen", stats.get("attachments_downloaded", 0)),
            ("Attachments wiederverwendet", stats.get("attachments_skipped", 0)),
            ("Attachments nur verlinkt (extern)", stats.get("attachments_linked", 0)),
            ("API-Requests", api.get("requests", 0)),
            ("API-Retries", api.get("retries", 0)),
            ("HTTP 429", api.get("rate_limited", 0)),
        ]
        lines += [f"| {label} | {value} |" for label, value in rows]

        def cell(value: Any) -> str:
            return " ".join(str(value).split()).replace("|", "\\|")

        def link(path: str, name: str) -> str:
            # "|" must be escaped inside a table cell
            return self.wikilink(path, name).replace("|", "\\|")

        if summary.get("failures"):
            lines += ["", "## Fehler", "", "| Task | Projekt | Schritt | Fehler | Asana |", "|---|---|---|---|---|"]
            for f in summary["failures"]:
                name = link(f["file"], f["name"]) if f.get("file") else cell(f["name"])
                url = f"https://app.asana.com/0/0/{f['gid']}"
                lines.append(
                    f"| {name} | {cell(f['project'])} | {f['stage']} | {cell(f['error'])} | [öffnen]({url}) |"
                )
        if summary.get("conflicts"):
            lines += ["", "## Konfliktkopien", "", "| Original | Kopie |", "|---|---|"]
            for c in summary["conflicts"]:
                lines.append(
                    f"| {link(c['file'], Path(c['file']).stem)} | {link(c['copy'], Path(c['copy']).stem)} |"
                )
        if summary.get("skipped_local"):
            lines += [
                "",
                "## Lokal bearbeitet, nicht überschrieben",
                "",
                "In Asana geändert; die Datei im Vault bleibt, wie sie ist.",
                "",
                "| Datei | Stand in Asana | Asana |",
                "|---|---|---|",
            ]
            for item in summary["skipped_local"]:
                url = f"https://app.asana.com/0/0/{item['gid']}"
                lines.append(
                    f"| {link(item['file'], Path(item['file']).stem)} | "
                    f"{item.get('modified_at') or ''} | [öffnen]({url}) |"
                )
        if summary.get("foreign_people"):
            lines += [
                "",
                "## Fremde Personen",
                "",
                "Warnung: Diese Personen kommen in den Daten vor und gehören nicht zu deinen "
                "Konten (`own_accounts`). Über sie wurde nichts geschrieben.",
                "",
            ]
            lines += [f"- {name}" for name in summary["foreign_people"]]
        if summary.get("unknown_hold_sections"):
            lines += [
                "",
                "## Unbekannte Namen in hold_sections",
                "",
                "Warnung: Diese Abschnitte kommen in keinem Projekt vor (Tippfehler?).",
                "",
            ]
            lines += [f"- {name}" for name in summary["unknown_hold_sections"]]
        if summary.get("overwritten"):
            lines += ["", "## Überschriebene lokale Änderungen", ""]
            for item in summary["overwritten"]:
                lines.append(f"- `{item['file']}`, Sicherung: `{item['backup']}`")
        for key, title in (
            ("archived", "Archiviert"),
            ("would_archive", "Würde archiviert (--apply-archive)"),
            ("moved", "Verschoben"),
        ):
            if summary.get(key):
                lines += ["", f"## {title}", ""]
                for item in summary[key]:
                    target = f" → `{item['to']}`" if item.get("to") else ""
                    lines.append(f"- {item['reason']}: `{item['from']}`{target}")
        if "migration_status" in summary:
            lines += ["", *migration_status.render(summary["migration_status"], link)]
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------
    # Private helper methods
    # ------------------------------------------------------------------

    @staticmethod
    def _date(value: Optional[str]) -> str:
        """Return an ISO date or timestamp as ``dd.mm.yyyy``."""
        try:
            return date.fromisoformat((value or "")[:10]).strftime("%d.%m.%Y")
        except ValueError:
            return value or "Unbekannt"

    def _status_line(self, task: Dict[str, Any]) -> str:
        parts = ["✅ Erledigt" if task.get("completed") else "⏳ Offen"]
        due = task.get("due_on") or task.get("due_at")
        if due:
            parts.append(f"📅 {self._date(due)}")
        assignee = (task.get("assignee") or {}).get("name")
        if assignee:
            parts.append(f"👤 {assignee}")
        section = self._section_name(task)
        if section:
            parts.append(f"📍 {section}")
        if task.get("permalink_url"):
            parts.append(f"[In Asana öffnen]({task['permalink_url']})")
        return " • ".join(parts)

    def _comment_blocks(self, stories: List[Dict]) -> List[str]:
        """One callout per comment, one line per added attachment."""
        blocks = []
        for story in sorted(stories, key=lambda s: s.get("created_at") or ""):
            kind = story_kind(story)
            author = (story.get("created_by") or {}).get("name", "Unbekannt")
            heading = self._date(story.get("created_at"))
            if self.profile.people:
                heading = f"{author} · {heading}"
            if kind == "comment":
                text = self._rich_text(story.get("html_text"), story.get("text"))
                if text:
                    quoted = [f"> {line}".rstrip() for line in text.split("\n")]
                    blocks.append("\n".join([f"> [!quote] {heading}", *quoted]))
            elif kind == "attachment_added":
                name = (story.get("attachment") or {}).get("name") or (
                    # The text of the event names who did it
                    story.get("text") if self.profile.people else None
                )
                blocks.append(f"📎 {heading}: {name or 'Anhang hinzugefügt'}")
        return blocks

    def _details_block(
        self, task: Dict[str, Any], project_name: str, data_path: Optional[str]
    ) -> str:
        """The collapsed callout with everything else about the task."""
        def person(value: Optional[Dict]) -> str:
            value = value or {}
            name = value.get("name") or ""
            email = value.get("email")
            return f"{name} ({email})" if name and email else name

        def when(value: Optional[str], who: Optional[Dict] = None) -> str:
            by = (who or {}).get("name")
            if not value:
                return ""
            return self._date(value) + (f" von {by}" if by else "")

        others = ", ".join(
            p["name"] for p in task.get("projects") or []
            if p.get("name") and p["name"] != project_name
        )
        tags = " ".join(
            f"#{t['name'].replace(' ', '-').lower()}"
            for t in task.get("tags") or []
            if t.get("name")
        )
        subtype = task.get("resource_subtype")
        rows = [
            ("Projekt", project_name),
            ("Abschnitt", self._section_name(task)),
            ("Auch in", others),
            ("Übergeordnet", (task.get("parent") or {}).get("name")),
            ("Zuständig", person(task.get("assignee"))),
            ("Erstellt", when(task.get("created_at"), task.get("created_by"))),
            ("Geändert", when(task.get("modified_at"))),
            ("Start", when(task.get("start_on") or task.get("start_at"))),
            ("Erledigt", when(task.get("completed_at"), task.get("completed_by"))),
            ("Follower", ", ".join(f["name"] for f in task.get("followers") or [] if f.get("name"))),
            ("Tags", tags),
            ("Typ", subtype if subtype != "default_task" else None),
            ("Genehmigung", task.get("approval_status")),
            # The GID index relies on this line when there is no frontmatter
            ("Asana ID", f"`{task['gid']}`" if task.get("gid") else None),
            ("Rohdaten", f"`{data_path}`" if data_path else None),
        ]
        lines = [f"> - **{label}**: {value}" for label, value in rows if value]
        return "\n".join(["> [!info]- Details", *lines])

    @staticmethod
    def _custom_field_lines(custom_fields: Optional[List[Dict]]) -> List[str]:
        lines = []
        for field in custom_fields or []:
            # display_value covers every field type
            value = next(
                (
                    v for v in (
                        field.get("display_value"),
                        field.get("text_value"),
                        field.get("number_value"),
                        (field.get("enum_value") or {}).get("name"),
                    )
                    if v not in (None, "")
                ),
                None,
            )
            if value is not None:
                lines.append(f"- **{field.get('name', 'Unknown')}**: {value}")
        return lines

    def _attachment_line(self, attachment: Dict[str, str]) -> str:
        if "path" in attachment:
            path = attachment["path"]
            if self.profile.zones or is_image(path):
                return f"![[{path}]]"
            return f"[[{path}|{self.link_text(Path(path).name)}]]"
        name = self.link_text(attachment.get("name"))
        host = attachment.get("host", "extern")
        if not attachment.get("url"):
            return f"- {name} (bei {host}, kein Link verfügbar)"
        return f"- [{name}](<{attachment['url']}>) ({host})"
