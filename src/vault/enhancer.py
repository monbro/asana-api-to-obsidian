"""
Vault enhancement: smart tagging, related notes, hubs and search tools.

The enhancer only writes to the enhancer zone, the ``tags``/``related``
frontmatter fields and its own files.  Running it twice gives the same result.
Templates that are meant to be filled in are created once and then left alone.
"""

import difflib
import logging
import random
import re
from collections import defaultdict
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Set

from src.config import SKIP_FILENAMES, VaultConfig
from src.export.formatter import MarkdownFormatter
from src.export.frontmatter import parse_frontmatter, render_frontmatter
from src.export.zones import extract_zones, set_zone
from src.utils.files import atomic_write_text, sanitize_filename
from src.vault.safety import VaultActions
from src.vault.scanner import VaultScanner

logger = logging.getLogger(__name__)

CLIENT_CATEGORIES = [
    "client_file_reorganization",
    "client_hub",
    "client_outcomes",
    "client_templates",
]

# Run by run_all(), in this order
_STANDARD_CATEGORIES = {
    "smart_tagging": "implement_smart_tagging",
    "relationship_graph": "implement_relationship_graph",
    "project_navigation": "improve_project_navigation",
    "zettelkasten": "implement_zettelkasten",
    "coaching_methods": "create_coaching_methods_book",
    "client_hub": "create_client_hub",
    "client_outcomes": "implement_client_outcomes",
    "client_templates": "create_client_templates",
    "personal_dashboard": "create_personal_dashboard",
    "search_discovery": "create_search_discovery_tools",
}

ALL_CATEGORIES = [*_STANDARD_CATEGORIES, "client_file_reorganization"]

_DIFF_LINES = 20

_STOPWORDS = frozenset("""
about after again also been before being between could does doing down during each
from further have having here into just more most other over same should some such
than that their them then there these they this those through under until very what
when where which while will with would your
aber alle allem allen aller alles also andere anderen auch auf beim bereits bis bist
dabei damit danach dann dass dein deine denn dem den der des dich diese diesem diesen
dieser dieses doch dort durch eine einem einen einer eines etwas euch euer für gegen
haben hatte hier hinter ihre ihrem ihren ihrer immer jede jedem jeden jeder jetzt kann
kein keine können machen mehr mein meine mich muss nach nicht nichts noch oder ohne
schon sehr sein seine sich sind soll sollte sonst über unser unter viel vom von vor
während waren warum weil weiter welche wenn werde werden wieder wird wollen wurde zwischen
zum zur
""".split())

_GENERIC_CLIENT_FILE_RE = re.compile(
    r"^(Agenda(?:_\d+)?|Current Agenda(?:_\d+)?|Session(?:s)?(?: Notes| Archive)?(?:_\d+)?|"
    r"Workspace(?:_\d+)?|Notes(?:_\d+)?|Protokoll|Protocoll)\.md$"
)

_CLIENT_NAME_LINE_PATTERNS = (
    re.compile(r"📍\s*(.+)"),
    re.compile(r"- \*\*Section\*\*:\s*(.+)"),
)

_CLIENT_PREFIX_RE = re.compile(r"^(jc|kiz|digicamp)\s*[:\-]\s*", re.IGNORECASE)
_TRAILING_DATE_RE = re.compile(r"\s+(\d{1,2}\.\d{1,2}(?:\.\d{2,4})?|20\d{2})\s*$")

_NON_NAME_TOKENS = {
    "archived",
    "einzelpersonen",
    "gruenderberatung",
    "grunderberatung",
    "gründerberatung",
    "clients",
    "client",
}


def jaccard(a: Set[str], b: Set[str]) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def keywords(text: str) -> Set[str]:
    """Lower-case words of at least four letters without stopwords."""
    words = re.findall(r"\b\w+\b", text.lower())
    return {w for w in words if len(w) >= 4 and w not in _STOPWORDS}


class VaultEnhancer:
    """Apply post-export enhancements to an Obsidian vault.

    Usage::

        enhancer = VaultEnhancer(Path("./vault"), dry_run=True)
        enhancer.run_all()  # with dry_run: only prints diffs
    """

    def __init__(
        self,
        vault_path: Path,
        config: Optional[VaultConfig] = None,
        dry_run: bool = False,
    ) -> None:
        self.vault_path = vault_path
        self.config = config or VaultConfig()
        self.dry_run = dry_run
        self.scanner = VaultScanner(vault_path, self.config)
        self.formatter = MarkdownFormatter()
        self.tasks: List[Dict] = []
        self.projects: Dict[str, List[Dict]] = {}
        self.clients: List[Dict] = []
        self._pending: Dict[Path, str] = {}  # dry run: content not written

    def load(self) -> None:
        """Scan the vault and populate ``tasks``, ``projects``, and ``clients``."""
        logger.info("Scanning vault at %s …", self.vault_path)
        self.projects = self.scanner.scan_vault_by_project()
        self.tasks = [t for tasks in self.projects.values() for t in tasks]
        self.clients = [
            t for t in self._own_tasks() if t["project"] in self.config.client_projects
        ]
        logger.info(
            "Found %d tasks across %d projects.", len(self.tasks), len(self.projects)
        )

    def run_all(self) -> None:
        """Run all enhancement categories (no file moves)."""
        if not self.tasks:
            self.load()
        logger.info("VAULT ENHANCEMENT — ALL CATEGORIES")
        for method in _STANDARD_CATEGORIES.values():
            getattr(self, method)()
        self.show_pending_changes()
        logger.info("Enhancement complete.")

    def run_category(self, name: str, apply_moves: bool = False) -> None:
        """Run one category by its command line name."""
        if name == "client_file_reorganization":
            self.reorganize_client_files(dry_run=self.dry_run or not apply_moves)
        else:
            getattr(self, _STANDARD_CATEGORIES[name])()
        self.show_pending_changes()

    # ------------------------------------------------------------------
    # File access (dry-run aware)
    # ------------------------------------------------------------------

    def _read(self, path: Path) -> str:
        if path in self._pending:
            return self._pending[path]
        return path.read_text(encoding="utf-8")

    def _exists(self, path: Path) -> bool:
        return path in self._pending or path.is_file()

    def _write(self, path: Path, content: str) -> bool:
        """Write if the content differs; returns whether it did."""
        if self._exists(path) and self._read(path) == content:
            return False
        if self.dry_run:
            self._pending[path] = content
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(path, content)
        return True

    def _write_hub(self, path: Path, body: str) -> None:
        """Write a generated file; ``enhanced_at`` changes only with the content."""
        if self._exists(path):
            _, old_body = parse_frontmatter(self._read(path))
            if old_body == body:
                return
        head = render_frontmatter({"type": "hub", "enhanced_at": date.today()})
        self._write(path, head + body)

    def _create_once(self, path: Path, body: str) -> None:
        """Create a file the user is meant to edit; never overwrite it."""
        if not self._exists(path):
            self._write(path, render_frontmatter({"type": "hub"}) + body)

    def show_pending_changes(self) -> None:
        """Dry run: print a shortened diff for every file that would change."""
        for path, new in sorted(self._pending.items()):
            old = path.read_text(encoding="utf-8") if path.is_file() else ""
            name = path.relative_to(self.vault_path).as_posix()
            diff = list(
                difflib.unified_diff(
                    old.splitlines(), new.splitlines(), name, name, lineterm=""
                )
            )
            print("\n".join(diff[:_DIFF_LINES]))
            if len(diff) > _DIFF_LINES:
                print(f"… ({len(diff) - _DIFF_LINES} more lines)")
        self._pending.clear()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _own_tasks(self) -> List[Dict]:
        """Tasks without cross-project reference stubs."""
        return [t for t in self.tasks if t["type"] != "reference"]

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.vault_path).as_posix()

    def _link(self, task: Dict, name: Optional[str] = None) -> str:
        return self.formatter.wikilink(
            self._relative(task["path"]), name or task["title"]
        )

    def _tasks_in(self, projects) -> List[Dict]:
        return sorted(
            (t for t in self._own_tasks() if t["project"] in projects),
            key=lambda t: (t["title"], str(t["path"])),
        )

    def _project_folder(self, projects) -> Optional[Path]:
        """Folder of the first configured project, if it exists."""
        folder = self.vault_path / sanitize_filename(projects[0])
        return folder if folder.is_dir() else None

    # ------------------------------------------------------------------
    # CATEGORY 1: OBSIDIAN INTEGRATION
    # ------------------------------------------------------------------

    def implement_smart_tagging(self) -> None:
        """1A: Add tags to the frontmatter of all task files."""
        logger.info("CATEGORY 1A: Smart Tagging")
        updated = 0
        for task in self.tasks:
            if task["tags"]:
                content = self._add_tags(task["path"], task["tags"])
                updated += self._write(task["path"], content)
        logger.info("Updated %d tasks with smart tags.", updated)

    def _add_tags(self, path: Path, tags: List[str]) -> str:
        """Return the file content with *tags* added to the frontmatter."""
        content = self._read(path)
        data, body = parse_frontmatter(content)
        if not data and content.startswith("---\n"):
            logger.warning("Unreadable frontmatter, not tagging %s.", path)
            return content
        current = data.get("tags") or []
        if isinstance(current, str):
            current = [current]
        new = sorted({t.lstrip("#") for t in tags} - set(current))
        if not new:
            return content
        data["tags"] = current + new
        return render_frontmatter(data) + body

    def implement_relationship_graph(self) -> None:
        """1B: Link related items (recomputed on every run)."""
        logger.info("CATEGORY 1B: Relationship Graph")
        own = self._own_tasks()
        words = {t["path"]: keywords(f"{t['title']} {t['text']}") for t in own}
        changed = 0
        for task in own:
            changed += self._write_related(task, self._find_related_items(task, words))
        logger.info("Updated related items in %d files.", changed)

    def _find_related_items(
        self, task: Dict, words: Dict[Path, Set[str]]
    ) -> List[Dict]:
        """Return the most similar tasks by Jaccard index of title and description."""
        mine = words[task["path"]]
        scored = []
        for other in self._own_tasks():
            if other["path"] == task["path"]:
                continue
            score = jaccard(mine, words[other["path"]])
            if score >= self.config.related_min_similarity:
                scored.append((-score, other["title"], str(other["path"]), other))
        return [item[-1] for item in sorted(scored)[: self.config.related_max_items]]

    def _write_related(self, task: Dict, related: List[Dict]) -> bool:
        """Write *related* into the enhancer zone and the ``related`` field."""
        content = self._read(task["path"])
        section = ""
        if related:
            section = "## 🔗 Related Items\n\n" + "".join(
                f"- {self._link(item)} ({item['project']})\n" for item in related
            )
        elif "enhancer" not in extract_zones(content):
            return False
        new_content = set_zone(content, "enhancer", section)
        data, body = parse_frontmatter(new_content)
        if data:
            data["related"] = [
                f"[[{self._relative(item['path'])[:-3]}]]" for item in related
            ]
            if not related:
                del data["related"]
            new_content = render_frontmatter(data) + body
        return self._write(task["path"], new_content)

    def improve_project_navigation(self) -> None:
        """1C: Add an overview to the INDEX.md of large projects."""
        logger.info("CATEGORY 1C: Project Navigation")
        improved = 0
        for project_name in sorted(self.projects):
            tasks = self._tasks_in((project_name,))
            index = self.vault_path / project_name / "INDEX.md"
            if len(tasks) > 10 and self._exists(index):
                improved += self._enhance_project_index(index, tasks)
        logger.info("Improved %d project indices.", improved)

    def _enhance_project_index(self, index: Path, tasks: List[Dict]) -> bool:
        grouped: Dict[str, list] = defaultdict(list)
        for t in tasks:
            grouped[t["context"]].append(t)
        lines = [
            "## 🧭 Overview",
            "",
            f"📊 **{len(tasks)} Items**",
            "",
            "## 🔍 Quick Filters",
            "",
            "- (tag:#active) Active Only",
            "- (tag:#client) Client-Related",
            "",
        ]
        labels = {"client": "Client", "method": "Methods", "learning": "Learning",
                  "template": "Templates", "reference": "References", "general": "General"}
        for context, label in labels.items():
            if context in grouped:
                lines += [f"### {label}", ""]
                lines += [f"- {self._link(t)}" for t in grouped[context][:20]]
                lines.append("")
        # Only the enhancer zone: the rest belongs to the exporter
        content = set_zone(self._read(index), "enhancer", "\n".join(lines))
        return self._write(index, content)

    # ------------------------------------------------------------------
    # CATEGORY 2: KNOWLEDGE BASE
    # ------------------------------------------------------------------

    def implement_zettelkasten(self) -> None:
        """2A: Create a Zettelkasten hub for the resource project."""
        logger.info("CATEGORY 2A: Zettelkasten")
        folder = self._project_folder(self.config.resource_projects)
        if not folder:
            return
        resources = self._tasks_in(self.config.resource_projects)
        categories = self._categorize_resources(resources)
        lines = ["# 🧠 Zettelkasten - Knowledge Base Hub", ""]
        for category, items in sorted(categories.items()):
            lines += [f"### {category} ({len(items)} Items)", ""]
            lines += [f"- {self._link(item)}" for item in items[:10]]
            if len(items) > 10:
                lines.append(f"- … and {len(items) - 10} more")
            lines.append("")
        self._write_hub(folder / "00_ZETTELKASTEN_HUB.md", "\n".join(lines))

    def _categorize_resources(self, tasks: List[Dict]) -> Dict[str, List[Dict]]:
        kw_map = {
            "Core Concepts": ["konzept", "concept", "principle", "prinzip", "grundlagen"],
            "Methods & Techniques": ["methode", "method", "technique", "technik", "prozess"],
            "Case Studies": ["case", "example", "beispiel", "story", "geschichte"],
            "Tools & Resources": ["tool", "vorlage", "template", "checklist", "worksheet"],
            "References": ["referenz", "reference", "link", "artikel", "article", "buch"],
        }
        result: Dict[str, List[Dict]] = defaultdict(list)
        for task in tasks:
            text = f"{task['title']} {task['text']}".lower()
            category = next(
                (c for c, words in kw_map.items() if any(w in text for w in words)),
                "General",
            )
            result[category].append(task)
        return dict(result)

    def create_coaching_methods_book(self) -> None:
        """2B: Build a structured Coaching Methods Handbook file."""
        logger.info("CATEGORY 2B: Coaching Methods Book")
        folder = self._project_folder(self.config.method_projects)
        if not folder:
            return
        methods = self._tasks_in(self.config.method_projects)
        lines = ["# 📖 Coaching Methods Handbook", ""]
        for method in methods:
            lines.append(f"### {self._link(method)}")
            lines.append(f"**Quelle:** {method['project']}")
            if method["text"]:
                excerpt = " ".join(method["text"].split())[:200]
                lines.append(f"\n{excerpt.replace('[[', '(').replace(']]', ')')}…")
            lines.append("")
        self._write_hub(folder / "_METHODS_BOOK.md", "\n".join(lines))

    # ------------------------------------------------------------------
    # CATEGORY 3: CLIENT HUB
    # ------------------------------------------------------------------

    def create_client_hub(self) -> None:
        """3A: Create _CLIENTS_HUB with profiles and linked resources."""
        logger.info("CATEGORY 3A: Client Hub")
        if not self.clients:
            return
        hub = self.vault_path / "_CLIENTS_HUB"
        index = ["# 👥 Client Hub", "", f"Zentrale Verwaltung aller {len(self.clients)} Klienten.", ""]
        used: Set[str] = set()
        for client in sorted(self.clients, key=lambda c: (c["title"], str(c["path"]))):
            base = sanitize_filename(client["title"]) or "client"
            name, counter = base, 0
            while name.casefold() in used:
                counter += 1
                name = f"{base}_{counter}"
            used.add(name.casefold())
            self._write_client_profile(client, hub / f"{name}.md")
            index.append(
                f"- {self.formatter.wikilink(f'_CLIENTS_HUB/{name}.md', client['title'])}"
            )
        self._write_hub(hub / "_INDEX.md", "\n".join(index) + "\n")

    def _write_client_profile(self, client: Dict, path: Path) -> None:
        title = client["title"].lower()
        resources = [
            t for t in self._tasks_in(self.config.client_resource_projects)
            if title in f"{t['title']} {t['text']}".lower()
        ]
        lines = [f"# {client['title']}", "", "## 📋 Profil", ""]
        if client.get("assignee"):
            lines.append(f"**Coach:** {client['assignee']}")
        if client.get("due_date"):
            lines.append(f"**Nächster Termin:** {client['due_date']}")
        lines += ["", "## 📚 Zugehörige Ressourcen", ""]
        lines += [f"- {self._link(r)}" for r in resources[:10]] or [
            "*Keine spezifischen Ressourcen*"
        ]
        lines += [
            "", "## 📝 Original Task", "",
            self._link(client, f"{client['title']} ({client['project']})"),
            "", "---", "",
            "[[_CLIENTS_HUB/_INDEX|← Client Hub]]", "",
        ]
        self._write_hub(path, "\n".join(lines))

    def implement_client_outcomes(self) -> None:
        """3B: Create the outcomes tracking sheet (once; the user fills it in)."""
        logger.info("CATEGORY 3B: Client Outcomes")
        if not self.clients:
            return
        lines = ["# 📈 Client Outcomes & Results", ""]
        for client in sorted(self.clients, key=lambda c: c["title"]):
            lines += [f"### {client['title']}", "- **Status:** Aktiv",
                      "- **Outcome:** (To be documented)", ""]
        self._create_once(
            self.vault_path / "_CLIENTS_HUB" / "_OUTCOMES_TRACKER.md", "\n".join(lines)
        )

    # ------------------------------------------------------------------
    # CATEGORY 5B: CLIENT PROJECT TEMPLATES
    # ------------------------------------------------------------------

    def create_client_templates(self) -> None:
        """5B: Create templates for new client projects (once)."""
        logger.info("CATEGORY 5B: Client Templates")
        folder = self.vault_path / "_CLIENT_TEMPLATES"
        templates = {
            "01_WELCOME_PACKAGE": (
                "📦 Welcome Package",
                "# 📦 Welcome Package - [CLIENT NAME]\n\n[Deine Willkommens-Info hier.]\n",
            ),
            "02_FIRST_CALL_AGENDA": (
                "📞 Erstes Call Agenda",
                "# 📞 Erstes Coaching-Call Agenda - [CLIENT NAME]\n\n"
                "**Datum:** [DATE]  \n**Dauer:** 60 min\n\n"
                "## Agenda\n\n1. Warm-up (10 min)\n2. Situation (15 min)\n"
                "3. Goal Setting (15 min)\n4. Prozess (10 min)\n5. Closure (10 min)\n",
            ),
            "03_COACHING_PROCESS": (
                "🎯 Coaching Process Blueprint",
                "# 🎯 Coaching Process Blueprint - [CLIENT NAME]\n\n"
                "## Phase 1: Discovery\n## Phase 2: Planning\n## Phase 3: Interventions\n"
                "## Phase 4: Closure\n",
            ),
            "04_FOLLOWUP_SCHEDULE": (
                "⏰ Follow-up Schedule",
                "# ⏰ Follow-up Schedule - [CLIENT NAME]\n\n"
                "## Meilensteine\n\n- [ ] Week 1\n- [ ] Week 4\n- [ ] Week 8\n",
            ),
            "05_RESOURCES_CHECKLIST": (
                "✓ Resources Checklist",
                "# ✓ Resources Checklist - [CLIENT NAME]\n\n"
                "## Relevante Methoden\n\n- [ ] Aktives Zuhören\n- [ ] Reframing\n",
            ),
        }
        index = ["# 📋 Client Project Templates", "",
                 "Vorlagen für neue Client-Projekte. Copy & Paste in ein neues Client-Projekt!",
                 "", "## Verfügbare Templates", ""]
        for number, (name, (label, body)) in enumerate(templates.items(), start=1):
            self._create_once(folder / f"{name}.md", body)
            index.append(f"{number}. [[_CLIENT_TEMPLATES/{name}|{label}]]")
        self._write_hub(folder / "_INDEX.md", "\n".join(index) + "\n")

    # ------------------------------------------------------------------
    # CATEGORY 6A: PERSONAL DASHBOARD
    # ------------------------------------------------------------------

    def create_personal_dashboard(self) -> None:
        """6A: Generate the dashboard; date queries are evaluated by Dataview."""
        logger.info("CATEGORY 6A: Personal Dashboard")
        next_project = self.config.active_projects[0]
        next_tasks = self._tasks_in((next_project,))
        active_projects = [
            n for n, ts in self.projects.items() if ts and not n.startswith("_")
        ]
        areas: Dict[str, int] = defaultdict(int)
        for name in self.projects:
            if name.startswith("_"):
                area = "System"
            elif name.startswith("="):
                area = "Resources/Knowledge"
            elif name.startswith("@"):
                area = "Thought/Ideas"
            elif any(x in name for x in ("Client", "CRM")):
                area = "Client Work"
            else:
                area = "Active Projects"
            areas[area] += len(self._tasks_in((name,)))

        total = sum(areas.values()) or 1
        area_lines = []
        for area, count in sorted(areas.items(), key=lambda x: (-x[1], x[0])):
            share = count / total * 100
            bar = "█" * int(share / 5) + "░" * (20 - int(share / 5))
            area_lines.append(f"- **{area}** {bar} {int(share)}% ({count})")

        def query(condition: str) -> List[str]:
            return [
                "```dataview",
                'TABLE due, project, assignee FROM ""',
                f'WHERE type = "task" AND status = "open" AND {condition}',
                "SORT due",
                "```",
            ]

        links = [
            (self.vault_path / "_CLIENTS_HUB" / "_INDEX.md", "👥 Client Hub"),
            (self.vault_path / self.config.resource_projects[0] / "00_ZETTELKASTEN_HUB.md", "🧠 Zettelkasten"),
            (self.vault_path / self.config.method_projects[0] / "_METHODS_BOOK.md", "📖 Methods Handbook"),
            (self.vault_path / next_project / "INDEX.md", "⏳ Next Actions"),
        ]
        lines = [
            "# 📊 Personal Dashboard", "",
            "## 🎯 Snapshot", "",
            f"- ⏳ Sofort ({next_project}): **{len(next_tasks)}**",
            f"- 👥 Clients: **{len(self.clients)}**",
            f"- 📁 Aktive Projekte: **{len(active_projects)}**",
            "", "## ⏰ Überfällig", "",
            *query("due AND due < date(today)"),
            "", "## ⭐ Diese Woche", "",
            *query("due >= date(today) AND due <= date(today) + dur(7 days)"),
            "", f"## ⏳ {next_project}", "",
            *([f"- [ ] {self._link(t)}" for t in next_tasks[:10]] or ["- (Keine)"]),
            "", "## 📈 Verteilung", "",
            *area_lines,
            "", "## 🚀 Quick Links", "",
            *[
                f"- {self.formatter.wikilink(self._relative(p), label)}"
                for p, label in links if self._exists(p)
            ],
            "",
        ]
        self._write_hub(self.vault_path / "_PERSONAL_DASHBOARD.md", "\n".join(lines))

    # ------------------------------------------------------------------
    # CATEGORY 6B: SEARCH & DISCOVERY
    # ------------------------------------------------------------------

    def create_search_discovery_tools(self) -> None:
        """6B: Search guide, faceted search and discovery suggestions."""
        logger.info("CATEGORY 6B: Search & Discovery")
        folder = self._project_folder(self.config.resource_projects)
        if not folder:
            return
        resources = self._tasks_in(self.config.resource_projects)

        found: Dict[str, set] = defaultdict(set)
        for task in resources:
            for word in re.findall(r"\b\w+\b", task["title"].lower()):
                if len(word) > 4:
                    found[word].add(task["title"])
        top = sorted(found.items(), key=lambda x: (-len(x[1]), x[0]))[:30]
        self._write_hub(
            folder / "_SEARCH_GUIDE.md",
            f"# 🔍 Search Guide\n\n**Total Items:** {len(resources)}  \n"
            f"**Indexed Keywords:** {len(found)}\n\n## Top Keywords\n\n"
            + "".join(f"- `{word}` ({len(items)} items)\n" for word, items in top),
        )
        self._write_hub(
            folder / "_FACETED_SEARCH.md",
            "# 🔎 Faceted Search Interface\n\n"
            "Nutze Tags, Pfad-Filter und Volltextsuche für gezielte Suchen.\n",
        )
        # Same picks for a whole week, so that repeated runs change nothing
        year, week, _ = date.today().isocalendar()
        picks = random.Random(f"{year}-{week}").sample(resources, min(7, len(resources)))
        self._write_hub(
            folder / "_RANDOM_DISCOVERY.md",
            "# 🎲 Random Discovery\n\n"
            + "".join(f"- {self._link(p)}\n" for p in picks),
        )

    # ------------------------------------------------------------------
    # CATEGORY 7: CLIENT FILE REORGANIZATION
    # ------------------------------------------------------------------

    def reorganize_client_files(self, dry_run: bool = True) -> None:
        """7: Move generic client files into per-client folders when matchable.

        Only files directly in the client project folder with generic names like
        ``Agenda_12.md`` or ``Sessions_3.md`` are processed.  With ``dry_run``
        (default) the moves are only logged.  Real moves are backed up to
        ``_Backups/`` and listed in ``_Reports/``.
        """
        actions = VaultActions(self.vault_path)
        logger.info("CATEGORY 7: Client File Reorganization")
        clients_dir = self._project_folder(self.config.client_projects)
        if not clients_dir:
            logger.warning("Client project folder does not exist.")
            return

        known_clients = self._build_known_client_aliases(clients_dir)
        moved = 0
        unmatched = 0
        changed_folders: Set[Path] = set()

        for file_path in sorted(clients_dir.glob("*.md")):
            if file_path.name in SKIP_FILENAMES:
                continue
            if not _GENERIC_CLIENT_FILE_RE.match(file_path.name):
                continue

            content = file_path.read_text(encoding="utf-8")
            target_client = self._resolve_client_name(content, known_clients)
            if not target_client:
                unmatched += 1
                continue

            client_dir = clients_dir / (sanitize_filename(target_client) or "client")
            if dry_run:
                logger.info(
                    "[DRY RUN] Would move %s -> %s/", file_path.name, client_dir.name
                )
                continue
            actions.move(file_path, client_dir)
            moved += 1
            changed_folders.add(client_dir)

        for folder in sorted(changed_folders):
            self._write_client_folder_index(folder, actions)

        logger.info(
            "Reorganized client files: moved=%d, unmatched=%d, client_folders=%d",
            moved, unmatched, len(changed_folders),
        )

    # ------------------------------------------------------------------
    # Private: category 7 helpers
    # ------------------------------------------------------------------

    def _build_known_client_aliases(self, clients_dir: Path) -> Dict[str, str]:
        aliases: Dict[str, str] = {}
        for file_path in sorted(clients_dir.glob("*.md")):
            if file_path.name in {"INDEX.md", "README.md"}:
                continue
            if _GENERIC_CLIENT_FILE_RE.match(file_path.name):
                continue

            canonical = file_path.stem.strip()
            normalized = self._normalize_client_name(canonical)
            if normalized:
                aliases[normalized] = canonical
        return aliases

    def _resolve_client_name(
        self,
        content: str,
        known_clients: Dict[str, str],
    ) -> Optional[str]:
        candidates = self._extract_client_candidates(content)
        for candidate in candidates:
            normalized = self._normalize_client_name(candidate)
            if not normalized:
                continue

            exact = known_clients.get(normalized)
            if exact:
                return exact

            fuzzy = self._best_fuzzy_client_match(normalized, known_clients)
            if fuzzy:
                return fuzzy

            # If no known profile exists but the signal is strong enough,
            # use the extracted candidate as a new folder name.
            return candidate
        return None

    def _extract_client_candidates(self, content: str) -> List[str]:
        candidates: List[str] = []
        # Restrict extraction to the beginning of the file where metadata lines
        # and section headers are expected. This avoids random body false positives.
        head = "\n".join(content.splitlines()[:120])
        for pattern in _CLIENT_NAME_LINE_PATTERNS:
            for match in pattern.findall(head):
                cleaned = self._clean_client_name_hint(match)
                if cleaned and cleaned not in candidates:
                    candidates.append(cleaned)
        return candidates

    def _clean_client_name_hint(self, raw_hint: str) -> str:
        name = raw_hint.strip()
        name = _CLIENT_PREFIX_RE.sub("", name)
        name = _TRAILING_DATE_RE.sub("", name)
        name = re.sub(r"\([^)]*\)", "", name)
        name = re.sub(r"\s+-\s+.*$", "", name)
        name = re.sub(r"\s+", " ", name).strip(" -:")
        return name

    def _normalize_client_name(self, name: str) -> str:
        text = name.strip().lower()
        text = re.sub(r"\([^)]*\)", "", text)
        text = re.sub(r"[^\w\säöüß-]", " ", text)
        text = _CLIENT_PREFIX_RE.sub("", text)
        text = _TRAILING_DATE_RE.sub("", text)
        parts = [p for p in re.split(r"\s+", text) if p and p not in _NON_NAME_TOKENS]
        return " ".join(parts)

    def _best_fuzzy_client_match(
        self,
        normalized_candidate: str,
        known_clients: Dict[str, str],
    ) -> Optional[str]:
        best_name: Optional[str] = None
        best_score = 0.0
        cand_tokens = set(normalized_candidate.split())
        for known_normalized, canonical in known_clients.items():
            seq_score = SequenceMatcher(None, normalized_candidate, known_normalized).ratio()
            known_tokens = set(known_normalized.split())
            token_score = 0.0
            if cand_tokens or known_tokens:
                token_score = len(cand_tokens & known_tokens) / max(
                    1,
                    len(cand_tokens | known_tokens),
                )
            score = max(seq_score, token_score)
            if score > best_score:
                best_score = score
                best_name = canonical

        if best_score >= 0.72:
            return best_name
        return None

    def _write_client_folder_index(
        self, client_dir: Path, actions: VaultActions
    ) -> None:
        files = sorted(
            [p for p in client_dir.glob("*.md") if p.name != "INDEX.md"],
            key=lambda p: p.name.lower(),
        )
        lines = [f"# {client_dir.name}", "", "## Dateien", ""]
        if not files:
            lines.append("- (Keine Dateien)")
        else:
            for file_path in files:
                lines.append(
                    f"- {self.formatter.wikilink(self._relative(file_path), file_path.name)}"
                )
        lines += ["", f"Zuletzt aktualisiert: {datetime.now().strftime('%Y-%m-%d')}"]
        actions.overwrite(client_dir / "INDEX.md", "\n".join(lines))
