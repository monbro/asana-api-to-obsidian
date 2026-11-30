"""
Centralized configuration and constants for the Asana to Obsidian exporter.

All magic numbers and shared configuration live here so they are documented
and easy to adjust in one place.
"""

import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional, Tuple


# ---------------------------------------------------------------------------
# Asana API
# ---------------------------------------------------------------------------

ASANA_BASE_URL: str = "https://app.asana.com/api/1.0"

RATE_LIMIT_REQUESTS_PER_MINUTE: int = 120
"""Requests per minute across all threads. A conservative default."""

MAX_CONCURRENT_REQUESTS: int = 4
"""Maximum number of requests in flight at the same time."""

RETRY_MAX_ATTEMPTS: int = 6
"""Attempts per request for transient errors (429, 5xx, timeouts)."""

RETRY_BACKOFF_BASE: float = 1.5
"""Base seconds for exponential backoff."""

RETRY_BACKOFF_MAX: float = 60.0
"""Upper bound for a computed backoff (``Retry-After`` is always honoured)."""

PAGE_SIZE_MAX: int = 100
"""Maximum records per page enforced by the Asana API."""

REQUEST_TIMEOUT_SECONDS: int = 30
"""HTTP socket timeout for standard API calls."""

HEAD_REQUEST_TIMEOUT: int = 10
"""Short timeout for HEAD requests used to detect attachment content-type."""

ATTACHMENT_CHUNK_SIZE: int = 8192
"""Bytes per chunk when streaming attachment downloads."""

# opt_fields string reused across task-related API calls
TASK_OPT_FIELDS: str = (
    "gid,name,notes,completed,completed_at,completed_by.name,"
    "completed_by.email,due_on,due_at,start_on,start_at,assignee.name,"
    "assignee.email,assignee_status,created_by.name,created_by.email,"
    "created_at,modified_at,followers.name,followers.email,"
    "custom_fields.name,custom_fields.display_value,custom_fields.text_value,"
    "custom_fields.number_value,custom_fields.enum_value.name,"
    "projects.name,tags.name,parent.name,num_subtasks,"
    "resource_type,resource_subtype,approval_status,"
    "permalink_url,html_notes,memberships.project.gid,memberships.section.name,"
    "memberships.section.gid"
)

SUBTASK_OPT_FIELDS: str = (
    "gid,name,notes,completed,completed_at,completed_by.name,"
    "completed_by.email,due_on,due_at,start_on,start_at,assignee.name,"
    "assignee.email,assignee_status,created_by.name,created_by.email,"
    "created_at,modified_at,followers.name,followers.email,"
    "custom_fields.name,custom_fields.display_value,custom_fields.text_value,"
    "custom_fields.number_value,custom_fields.enum_value.name,"
    "num_subtasks,resource_type,resource_subtype,approval_status,"
    "permalink_url,html_notes"
)

STORY_OPT_FIELDS: str = (
    "gid,type,created_by.name,created_by.email,created_at,text,"
    "attachment.name,attachment.url,attachment.download_url,attachment.size,"
    "resource_subtype,html_text"
)

# Only requested in migration mode
MIGRATE_FIELD_OPT_FIELDS: str = (
    "custom_fields.resource_subtype,custom_fields.date_value,"
    "custom_fields.multi_enum_values.name,custom_fields.people_value.name,"
    "custom_fields.people_value.email"
)
DEPENDENCY_OPT_FIELDS: str = (
    "dependencies.gid,dependencies.name,dependents.gid,dependents.name"
)

NOTE_MIN_CHARS: int = 300
"""Description length from which an undated task counts as a note."""

# ---------------------------------------------------------------------------
# File system
# ---------------------------------------------------------------------------

FILENAME_MAX_LENGTH: int = 200
"""Maximum UTF-8 byte length of generated filenames (file systems allow 255)."""

READABLE_NAME_LENGTH: int = 80
"""Characters after which names of migrated files are cut at a word."""

FILENAME_INVALID_CHARS: str = '<>:"/\\|?*#^[]'
"""Characters invalid in filenames, or breaking Obsidian wikilinks (``#^[]|``)."""

STATE_FILENAME: str = ".asana_export_state.json"
"""Name of the incremental-backup state file stored in the vault root."""

# ---------------------------------------------------------------------------
# Vault scanner
# ---------------------------------------------------------------------------

SKIP_FILENAMES: frozenset = frozenset({"INDEX.md", "README.md"})
"""Markdown filenames that the vault scanner always skips."""

ARCHIVE_DIR: str = "_Archive"
TEMPLATE_DIR: str = "_Vorlagen"
"""Templates of a migrated vault."""
MY_TASKS_FOLDER: str = "_My Tasks"
DATA_DIR: str = "_Data"
"""Complete Asana data of every exported task, one JSON file per GID."""

MY_TASKS_GID: str = "my_tasks"
"""Pseudo project GID for the user's own tasks without any project."""

SKIP_DIRS: frozenset = frozenset(
    {"_Reports", "_Archive", "_Backups", "_Data", "_CLIENTS_HUB", "_CLIENT_TEMPLATES"}
)
"""Vault folders of the tool itself; the scanner ignores them."""

SUBTASK_FETCH_DEPTH: int = 2
"""Maximum depth to recursively fetch sub-subtasks. Prevents infinite loops
on deeply nested task hierarchies."""

# ---------------------------------------------------------------------------
# Content-type → file extension mapping for attachment downloads
# ---------------------------------------------------------------------------

CONTENT_TYPE_MAP: dict = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "text/plain": ".txt",
    "text/csv": ".csv",
}

# ---------------------------------------------------------------------------
# Settings dataclass (passed to entry-point constructors)
# ---------------------------------------------------------------------------


@dataclass
class ExporterSettings:
    """Runtime settings for the Asana exporter."""

    token: str
    """Asana Personal Access Token."""

    vault_path: Path
    """Absolute path to the target Obsidian vault directory."""

    debug: bool = False
    """Enable DEBUG-level logging when True."""

    project_filter: Optional[str] = None
    """When set, only the project whose name matches this string (case-insensitive)
    will be exported. All other projects are skipped."""

    conflict_policy: Optional[str] = None
    """How to handle local edits when the remote task changed.
    ``None``: ``overwrite`` in mirror mode, ``skip`` in migration mode.

    Supported values:
    - "overwrite": replace the local file with remote content.
    - "skip": keep the local file and skip the update.
    - "copy": keep the local file and write remote content to a conflict copy.
    """

    include_completed: Optional[bool] = None
    """Include completed tasks.  ``None``: only in migration mode."""

    completed_within_days: Optional[int] = None
    """If set, include completed tasks only when completed within this window."""

    max_workers: int = 4
    """Maximum number of worker threads for bounded concurrency."""

    requests_per_minute: int = RATE_LIMIT_REQUESTS_PER_MINUTE
    """Global request rate limit."""

    frontmatter: bool = True
    """Write YAML frontmatter into task files."""

    full_resync: bool = False
    """Rewrite all tasks even if unchanged (paths stay the same)."""

    rebuild_state: bool = False
    """Discard the state file and rebuild it from the files in the vault."""

    dry_run: bool = False
    """Read from Asana and report, but write nothing."""

    apply_archive: bool = False
    """Really move files of deleted/removed tasks into ``_Archive/``."""

    archive_completed: bool = False
    """Also archive files of completed tasks (needs ``apply_archive``)."""

    workspace: Optional[str] = None
    """Workspace name or GID; required if the user has more than one."""

    include_archived: Optional[bool] = None
    """Also export archived projects (into ``_Archive/Projects/``).
    ``None``: only in migration mode."""

    subtask_depth: int = SUBTASK_FETCH_DEPTH
    """How many levels of subtasks are embedded."""

    include_history: bool = False
    """Add Asana's system stories as a collapsed history block."""

    mode: Optional[str] = None
    """``mirror`` (default) or ``migrate``."""

    own_accounts: Tuple[str, ...] = ()
    """Names or e-mails of the user's other accounts (migration mode)."""

    note_projects: Tuple[str, ...] = ()
    task_projects: Tuple[str, ...] = ()
    note_min_chars: int = NOTE_MIN_CHARS

    hold_sections: Tuple[str, ...] = ()
    """Section names that mean "on hold" (migration mode)."""


# ---------------------------------------------------------------------------
# Vault configuration (optional <vault>/.asana2obsidian.toml)
# ---------------------------------------------------------------------------

CONFIG_FILENAME: str = ".asana2obsidian.toml"


class ConfigError(RuntimeError):
    """The configuration file is missing or invalid."""


@dataclass(frozen=True)
class VaultConfig:
    """Project names and thresholds used by scanner, enhancer and cleanup.

    Names refer to project folders in the vault.  Where one folder is needed
    (dashboard, hub files, client reorganisation) the first entry is used.
    """

    active_projects: Tuple[str, ...] = ("_ Next", "_ Inbox (Business)", "_ Scheduled")
    client_projects: Tuple[str, ...] = ("Clients",)
    client_resource_projects: Tuple[str, ...] = ("= Resources 4 Clients",)
    method_projects: Tuple[str, ...] = (
        "Methoden Koffer",
        "Systemische Methoden",
        "@ Thought Tank Business",
        "@ Thought Tank",
    )
    learning_projects: Tuple[str, ...] = (
        "= How to coach _ Read _ Research",
        "ICA Ausbildung",
        "@ Read _ Watch Coaching",
    )
    resource_projects: Tuple[str, ...] = ("= Resources 4 Me",)
    related_min_similarity: float = 0.15
    related_max_items: int = 5
    guide_whitelist: Tuple[str, ...] = (
        "Anleitung digitale Zusammenarbeit.md",
        "Anleitung Onlinekurs Zugang.md",
        "Business Profiling.md",
        "Coaching Contract.md",
        "Onboarding Checkliste.md",
        "Willkommensinfo Coaching.md",
    )
    mode: Optional[str] = None
    own_accounts: Tuple[str, ...] = ()
    note_projects: Tuple[str, ...] = ()
    task_projects: Tuple[str, ...] = ()
    note_min_chars: int = NOTE_MIN_CHARS
    hold_sections: Tuple[str, ...] = ()


# Keys in front of the first section
_TOP_LEVEL_KEYS = (
    "mode", "own_accounts", "note_projects", "task_projects", "note_min_chars"
)

_CONFIG_KEYS = {
    "projects": {
        "active": "active_projects",
        "clients": "client_projects",
        "client_resources": "client_resource_projects",
        "methods": "method_projects",
        "learning": "learning_projects",
        "resources": "resource_projects",
    },
    "enhancer": {
        "related_min_similarity": "related_min_similarity",
        "related_max_items": "related_max_items",
    },
    "cleanup": {"guide_whitelist": "guide_whitelist"},
    "umzug": {"hold_sections": "hold_sections"},
}


def load_vault_config(vault_path: Path, path: Optional[Path] = None) -> VaultConfig:
    """Read the configuration file; without one all defaults apply.

    Raises:
        ConfigError: If an explicit *path* is missing or the file is invalid.
    """
    if path is None:
        path = vault_path / CONFIG_FILENAME
        if not path.is_file():
            return VaultConfig()
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc

    defaults = VaultConfig()
    values = {}
    for section, entries in data.items():
        if section in _TOP_LEVEL_KEYS:
            values[section] = _check(
                f"{path}: {section}", entries, getattr(defaults, section)
            )
            continue
        keys = _CONFIG_KEYS.get(section)
        if keys is None or not isinstance(entries, dict):
            raise ConfigError(f"{path}: unknown section [{section}]")
        for key, value in entries.items():
            if key not in keys:
                raise ConfigError(f"{path}: unknown key {section}.{key}")
            name = keys[key]
            values[name] = _check(f"{path}: {section}.{key}", value, getattr(defaults, name))
    return replace(defaults, **values)


def _check(label: str, value, default):
    if label.endswith(": mode"):
        if value in ("mirror", "migrate"):
            return value
        raise ConfigError(f'{label} must be "mirror" or "migrate"')
    if isinstance(default, tuple):
        if isinstance(value, list) and all(isinstance(v, str) and v for v in value):
            if value or label.endswith(("guide_whitelist", "hold_sections")):
                return tuple(value)
        raise ConfigError(f"{label} must be a non-empty list of strings")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{label} must be a number")
    if isinstance(default, int) and not isinstance(value, int):
        raise ConfigError(f"{label} must be a whole number")
    return value
