"""
Centralized configuration and constants for the Asana to Obsidian exporter.

All magic numbers and shared configuration live here so they are documented
and easy to adjust in one place.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# Asana API
# ---------------------------------------------------------------------------

ASANA_BASE_URL: str = "https://app.asana.com/api/1.0"

RATE_LIMIT_REQUESTS_PER_MINUTE: int = 120
"""Requests per minute across all threads. Conservative default (plan 02, V1)."""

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
    "gid,name,description,notes,completed,completed_at,completed_by.name,"
    "completed_by.email,due_on,due_at,start_on,start_at,assignee.name,"
    "assignee.email,assignee_status,created_by.name,created_by.email,"
    "created_at,modified_at,followers.name,followers.email,custom_fields,"
    "attachments,projects.name,tags.name,parent.name,num_subtasks,"
    "num_attachments,resource_type,resource_subtype,approval_status,"
    "permalink_url,html_notes,memberships.section.name,memberships.section.gid"
)

SUBTASK_OPT_FIELDS: str = (
    "gid,name,description,notes,completed,completed_at,completed_by.name,"
    "completed_by.email,due_on,due_at,start_on,start_at,assignee.name,"
    "assignee.email,assignee_status,created_by.name,created_by.email,"
    "created_at,modified_at,followers.name,followers.email,custom_fields,"
    "attachments,num_subtasks,resource_type,resource_subtype,approval_status,"
    "permalink_url,html_notes"
)

STORY_OPT_FIELDS: str = (
    "gid,type,created_by.name,created_by.email,created_at,text,"
    "attachment.name,attachment.url,attachment.download_url,attachment.size,"
    "resource_subtype,html_text"
)

# ---------------------------------------------------------------------------
# File system
# ---------------------------------------------------------------------------

FILENAME_MAX_LENGTH: int = 200
"""OS-safe maximum character length for generated filenames."""

FILENAME_INVALID_CHARS: str = '<>:"/\\|?*'
"""Characters that are invalid in filenames on Windows and/or macOS/Linux."""

STATE_FILENAME: str = ".asana_export_state.json"
"""Name of the incremental-backup state file stored in the vault root."""

# ---------------------------------------------------------------------------
# Vault scanner
# ---------------------------------------------------------------------------

SKIP_FILENAMES: frozenset = frozenset({"INDEX.md", "README.md"})
"""Markdown filenames that the vault scanner always skips."""

SKIP_DIRS: frozenset = frozenset({"_Reports", "_Archive", "_Backups"})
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

    conflict_policy: str = "overwrite"
    """How to handle local edits when the remote task changed.

    Supported values:
    - "overwrite": replace the local file with remote content.
    - "skip": keep the local file and skip the update.
    - "copy": keep the local file and write remote content to a conflict copy.
    """

    include_completed: bool = False
    """When True, include completed tasks in the export."""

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
