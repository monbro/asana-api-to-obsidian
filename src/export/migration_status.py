"""
"Umzugsstand": is everything from Asana in the vault, so that Asana can go?

The result goes into the export report.  Completeness is only claimed for what
this run has loaded; limits of the run are named next to the verdict.
"""

import re
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from src.config import TEMPLATE_DIR
from src.export.frontmatter import parse_frontmatter, render_frontmatter
from src.export.run import Project
from src.export.state import ExportState

HEADING = "## Umzugsstand"

_ASANA_LINK = re.compile(r"https?://app\.asana\.com/")
_MORE_SUBTASKS = "## Weitere Unteraufgaben in Asana"
_SKIP_DIRS = frozenset({"_Reports", "_Backups", "_Data", TEMPLATE_DIR})


def collect(
    vault: Path,
    state: ExportState,
    projects: Dict[str, Project],
    wanted: Callable[[Dict], bool],
    failures: List[Dict],
    skipped_local: List[Dict],
    limits: List[str],
) -> Dict:
    """Compare what Asana listed with what the vault holds."""

    def file_of(gid: str) -> Optional[str]:
        path = state.get_task_path(gid)
        return path if path and (vault / path).is_file() else None

    tasks: Dict[str, Tuple[Dict, str]] = {}
    for project in projects.values():
        for task in project.tasks:
            tasks.setdefault(task["gid"], (task, project.name))
    # Subtasks of an exported task are part of its file
    parents = {
        gid for gid, (t, _) in tasks.items() if not t.get("parent") and wanted(t)
    }

    errors = {
        f["gid"]: f"{f['stage']}: {f['error']}"
        for f in failures
        if f["stage"] not in ("attachment", "project")
    }
    present, missing = 0, []
    for gid, (task, project_name) in tasks.items():
        parent = (task.get("parent") or {}).get("gid")
        path = file_of(parent if parent in parents else gid)
        if gid in errors:
            reason = f"Fehler ({errors[gid]})"
            if path:
                reason += ", die Datei ist nicht aktuell"
        elif path:
            reason = None
        elif not wanted(task):
            reason = "gefiltert (erledigt)"
        else:
            reason = "übersprungen (keine Datei im Vault)"
        present += bool(path)
        if reason:
            missing.append(
                {"gid": gid, "name": task.get("name") or "Untitled",
                 "project": project_name, "reason": reason}
            )

    links, cut = _scan(vault)
    return {
        "limits": limits,
        "tasks": len(tasks),
        "present": present,
        "missing": missing,
        "cut_subtasks": cut,
        "failed_projects": [f for f in failures if f["stage"] == "project"],
        "other_errors": [
            f for f in failures
            if f["stage"] not in ("attachment", "project") and f["gid"] not in tasks
        ],
        "attachments": {
            "downloaded": state.count_downloaded_attachments(vault),
            "linked": state.count_linked_attachments(),
            "failed": [f for f in failures if f["stage"] == "attachment"],
        },
        "asana_links": links,
        "skipped_local": skipped_local,
    }


def _scan(vault: Path) -> Tuple[List[Tuple[str, int]], List[str]]:
    """Files with links into Asana, and files with subtasks left in Asana."""
    links, cut = [], []
    for path in sorted(vault.rglob("*.md")):
        relative = path.relative_to(vault)
        if any(p in _SKIP_DIRS or p.startswith(".") for p in relative.parts[:-1]):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        data, body = parse_frontmatter(text)
        data.pop("asana_url", None)  # where the file came from
        count = len(_ASANA_LINK.findall(render_frontmatter(data) + body if data else body))
        if count:
            links.append((relative.as_posix(), count))
        if _MORE_SUBTASKS in body:
            cut.append(relative.as_posix())
    return links, cut


def is_complete(status: Dict) -> bool:
    return not (
        status["missing"]
        or status["cut_subtasks"]
        or status["failed_projects"]
        or status["other_errors"]
        or status["attachments"]["failed"]
    )


def render(status: Optional[Dict], link: Callable[[str, str], str]) -> List[str]:
    """Report lines; *link* makes a wikilink that may stand in a table."""
    if status is None:
        return [HEADING, "", "**nicht ermittelt**: Der Lauf wurde abgebrochen."]

    def cell(value) -> str:
        return " ".join(str(value).split()).replace("|", "\\|")

    def file_link(path: str) -> str:
        return link(path, Path(path).stem)

    def section(title: str, header: str, rows: Iterable[str]) -> List[str]:
        rows = list(rows)
        if not rows:
            return ["", f"### {title}", "", "Nichts."]
        columns = header.count("|") - 1
        return ["", f"### {title}", "", header, "|" + "---|" * columns, *rows]

    verdict = "vollständig" if is_complete(status) else "unvollständig"
    limits = f" ({'; '.join(status['limits'])})" if status["limits"] else ""
    lines = [
        HEADING,
        "",
        f"**{verdict}**{limits}",
        "",
        f"- Tasks in Asana: {status['tasks']}",
        f"- im Vault: {status['present']}",
    ]
    missing = [
        f"| {cell(m['name'])} | {cell(m['project'])} | {cell(m['reason'])} | "
        f"[öffnen](https://app.asana.com/0/0/{m['gid']}) |"
        for m in status["missing"]
    ]
    missing += [
        f"| Projekt {cell(f['name'])} | {cell(f['project'])} | "
        f"nicht geladen ({cell(f['error'])}) | |"
        for f in status["failed_projects"]
    ]
    missing += [
        f"| {file_link(p)} | | Unteraufgaben unterhalb von --subtask-depth | |"
        for p in status["cut_subtasks"]
    ]
    missing += [
        f"| {cell(f['name'])} | {cell(f['project'])} | "
        f"{cell(f['stage'])}: {cell(f['error'])} | |"
        for f in status["other_errors"]
    ]
    lines += section("Fehlt", "| Was | Projekt | Grund | Asana |", missing)

    attachments = status["attachments"]
    lines += [
        "",
        "### Anhänge",
        "",
        f"- heruntergeladen: {attachments['downloaded']}",
        f"- nur verlinkt: {attachments['linked']} (liegen bei Google Drive u. a. und "
        "bleiben dort)",
        f"- fehlgeschlagen: {len(attachments['failed'])}",
    ]
    lines += [
        f"    - {cell(f['name'])} ({cell(f['project'])}): {cell(f['error'])}"
        for f in attachments["failed"]
    ]
    lines += section(
        "Verbleibende Asana-Links (nach dem Abschalten von Asana tot)",
        "| Datei | Links |",
        (f"| {file_link(path)} | {count} |" for path, count in status["asana_links"]),
    )
    lines += section(
        "Lokal bearbeitet, in Asana neuer",
        "| Datei | Stand in Asana |",
        (
            f"| {file_link(i['file'])} | {i.get('modified_at') or ''} |"
            for i in status["skipped_local"]
        ),
    )
    return lines
