"""
Vault scanning and task parsing.

``VaultScanner`` provides the shared implementation that was previously
duplicated in both ``enhance_vault.py`` and ``enhance_vault_advanced.py``.
All vault-aware code that needs to read task files goes through this class.
"""

import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

from src.config import SKIP_DIRS, SKIP_FILENAMES, VaultConfig
from src.export.frontmatter import parse_frontmatter
from src.export.zones import strip_zones

logger = logging.getLogger(__name__)

class VaultScanner:
    """Scan an Obsidian vault and parse task markdown files into dicts.

    Usage::

        scanner = VaultScanner(Path("./obsidian-asana-import"))
        tasks = scanner.scan_vault()          # flat list
        by_proj = scanner.scan_vault_by_project()  # {project_name: [tasks]}
    """

    def __init__(self, vault_path: Path, config: Optional[VaultConfig] = None) -> None:
        self.vault_path = vault_path
        self.config = config or VaultConfig()

    # ------------------------------------------------------------------
    # Public scan methods
    # ------------------------------------------------------------------

    def scan_vault(self) -> List[Dict]:
        """Return all parsed task dicts as a flat list.

        Skips hidden directories (starting with ``"."``) and filenames in
        ``SKIP_FILENAMES``.
        """
        tasks: List[Dict] = []
        for project_dir in sorted(self.vault_path.iterdir()):
            if not self._is_project_dir(project_dir):
                continue
            project_name = project_dir.name
            for md_file in sorted(project_dir.glob("*.md")):
                if md_file.name in SKIP_FILENAMES:
                    continue
                task = self._parse_task(md_file, project_name)
                if task:
                    tasks.append(task)
        logger.info("Found %d tasks across %d project directories.", len(tasks), len(list(self.vault_path.iterdir())))
        return tasks

    def scan_vault_by_project(self) -> Dict[str, List[Dict]]:
        """Return parsed task dicts grouped by project name.

        Returns:
            ``{project_name: [task_dict, ...]}`` — projects with no parseable
            tasks are omitted.
        """
        by_project: Dict[str, List[Dict]] = defaultdict(list)
        for project_dir in sorted(self.vault_path.iterdir()):
            if not self._is_project_dir(project_dir):
                continue
            project_name = project_dir.name
            for md_file in sorted(project_dir.glob("*.md")):
                if md_file.name in SKIP_FILENAMES:
                    continue
                task = self._parse_task(md_file, project_name)
                if task:
                    by_project[project_name].append(task)
        return dict(by_project)

    @staticmethod
    def _is_project_dir(path: Path) -> bool:
        return (
            path.is_dir()
            and not path.name.startswith(".")
            and path.name not in SKIP_DIRS
        )

    # ------------------------------------------------------------------
    # Internal parsing helpers
    # ------------------------------------------------------------------

    def _parse_task(self, file_path: Path, project_name: str) -> Optional[Dict]:
        """Parse a single markdown task file into a dict.

        Returns ``None`` (and logs a warning) if the file cannot be read
        or parsed rather than raising.

        Keys in the returned dict:
        - ``path``          Path object
        - ``filename``      file name string
        - ``title``         H1 heading or file stem as fallback
        - ``project``       project_name argument
        - ``content``       full file text
        - ``due_date``      ISO date string or ``None``
        - ``assignee``      string or ``None``
        - ``section``       string or ``None``
        - ``custom_fields`` list of ``(name, value)`` tuples
        - ``context``       one of: client/method/learning/template/reference/general
        - ``type``          frontmatter type (``task`` without frontmatter)
        - ``text``          description and notes only
        - ``tags``          list of tag strings (with ``#`` prefix)
        """
        try:
            content = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("Could not read %s: %s", file_path, exc)
            return None

        try:
            # Title
            title_match = re.search(r"^# (.+?)$", content, re.MULTILINE)
            title = title_match.group(1) if title_match else file_path.stem

            # Due date
            due_match = re.search(r"\| Due Date \| (.+?) \|", content)
            due_date = due_match.group(1).strip() if due_match else None

            # Assignee
            assignee_match = re.search(
                r"\*\*Assigned to\*\*: (.+?)(?:\n|$)", content
            )
            assignee = assignee_match.group(1).strip() if assignee_match else None

            # Section
            section_match = re.search(
                r"\*\*(?:Section|Abschnitt)\*\*:\s*(.+?)(?:\n|$)", content
            )
            section = section_match.group(1).strip() if section_match else None

            # Custom fields
            custom_fields = re.findall(
                r"- \*\*(.+?)\*\*: (.+?)(?:\n|$)", content
            )

            # Frontmatter wins over the text patterns above
            data, _ = parse_frontmatter(content)
            if data:
                due_date = str(data["due"]) if data.get("due") else None
                assignee = data.get("assignee")
                section = data.get("section")
                custom_fields = [
                    (name, str(value))
                    for name, value in (data.get("custom_fields") or {}).items()
                    if value is not None
                ]

            kind = data.get("type") or "task"
            if kind == "hub":  # generated by the enhancer
                return None

            context = self._detect_context(
                title, project_name, [value for _, value in custom_fields]
            )
            tags = self._generate_tags(project_name, context)

            return {
                "path": file_path,
                "filename": file_path.name,
                "title": title,
                "project": project_name,
                "content": content,
                "due_date": due_date,
                "assignee": assignee,
                "section": section,
                "custom_fields": custom_fields,
                "context": context,
                "tags": tags,
                "type": kind,
                "text": self._description(data, content),
            }
        except Exception as exc:
            logger.warning("Error parsing %s: %s", file_path, exc)
            return None

    @staticmethod
    def _description(data: Dict, content: str) -> str:
        """Return the description section of a task file."""
        body = strip_zones(parse_frontmatter(content)[1] if data else content)
        sections = re.findall(
            r"^## (?:Beschreibung|Description|Notes)\n(.*?)(?=^## |^<details>|^> \[!|\Z)",
            body,
            re.MULTILINE | re.DOTALL,
        )
        return "\n".join(s.strip() for s in sections)

    def _detect_context(
        self, title: str, project_name: str, field_values: List[str]
    ) -> str:
        """Return a coarse category from title, project and custom fields only."""
        lower = " ".join([title, project_name, *field_values]).lower()
        if any(w in lower for w in ("client", "klient", "kundin", "kundencase")):
            return "client"
        if any(w in lower for w in ("methode", "technique", "prozess", "schritt")):
            return "method"
        if any(w in lower for w in ("learn", "lernen", "study", "research", "forschung")):
            return "learning"
        if any(w in lower for w in ("template", "vorlage", "checklist", "checkliste")):
            return "template"
        if any(w in lower for w in ("tool", "resource", "material", "referenz")):
            return "reference"
        return "general"

    def _generate_tags(self, project_name: str, context: str) -> List[str]:
        """Return tags that stay true over time (no due-date based tags)."""
        config = self.config
        tags = set()
        if project_name in config.active_projects:
            tags.add("#active")
        clients = (*config.client_projects, *config.client_resource_projects)
        if any(c in project_name for c in clients):
            tags.add("#client")
        if any(m in project_name for m in config.method_projects):
            tags.add("#method")
        if any(p in project_name for p in config.learning_projects):
            tags.add("#learning")
        if context != "general":
            tags.add(f"#{context}")
        if "[Outdated]" in project_name or "Archive" in project_name:
            tags.add("#archive")
        return sorted(tags)
