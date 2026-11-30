"""
Asana REST API client.

**Read-only:** nothing in here may change data in Asana.  Only ``GET`` and
``HEAD`` are ever sent, enforced by ``ReadOnlySession``.

Pure HTTP layer: knows nothing about markdown formatting, vault paths, or
export orchestration.  Failures raise ``AsanaApiError`` (``AsanaAuthError`` for
401 from Asana), so that missing data is never mistaken for empty data.

All requests share one ``RateLimiter``.  Transient errors (429, 5xx, timeouts,
connection errors) are retried.
"""

import filecmp
import logging
import os
import random
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union
from urllib.parse import urlparse

import requests

from src.api.rate_limiter import RateLimiter
from src.config import (
    ASANA_BASE_URL,
    ATTACHMENT_CHUNK_SIZE,
    CONTENT_TYPE_MAP,
    HEAD_REQUEST_TIMEOUT,
    DEPENDENCY_OPT_FIELDS,
    MAX_CONCURRENT_REQUESTS,
    MIGRATE_FIELD_OPT_FIELDS,
    PAGE_SIZE_MAX,
    RATE_LIMIT_REQUESTS_PER_MINUTE,
    REQUEST_TIMEOUT_SECONDS,
    RETRY_BACKOFF_BASE,
    RETRY_BACKOFF_MAX,
    RETRY_MAX_ATTEMPTS,
    STORY_OPT_FIELDS,
    SUBTASK_OPT_FIELDS,
    TASK_OPT_FIELDS,
)
from src.utils.files import ensure_unique_path, safe_delete, sanitize_filename

logger = logging.getLogger(__name__)

ALLOWED_HTTP_METHODS = frozenset({"GET", "HEAD"})

# The only host that ever receives the access token
_ASANA_HOST = "app.asana.com"

_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class AsanaWriteBlockedError(RuntimeError):
    """Raised when code tries to send anything other than a read request."""


@dataclass(frozen=True)
class ExternalLink:
    """An attachment hosted elsewhere (Drive, Dropbox, ...): only linked."""

    name: str
    url: str
    host: str


def story_kind(story: Dict) -> Optional[str]:
    """Return ``"comment"``, ``"attachment_added"`` or ``None`` (other history).

    Attachment events are system stories identified by ``resource_subtype``.
    """
    if story.get("type") == "comment" or story.get("resource_subtype") == "comment_added":
        return "comment"
    if "attachment_added" in (story.get("resource_subtype"), story.get("type")):
        return "attachment_added"
    return None


def _ensure_read_only(method: str) -> None:
    if method.upper() not in ALLOWED_HTTP_METHODS:
        raise AsanaWriteBlockedError(
            f"HTTP {method.upper()} is blocked: this tool only reads from Asana."
        )


class AsanaApiError(RuntimeError):
    """A request failed for good (after all retries)."""

    def __init__(
        self, message: str, endpoint: str, status: Optional[int] = None
    ) -> None:
        super().__init__(message)
        self.endpoint = endpoint
        self.status = status


class AsanaAuthError(AsanaApiError):
    """Asana rejected the token (401). The whole run should stop."""


class ReadOnlySession(requests.Session):
    """A ``requests.Session`` that refuses to send write requests."""

    def request(self, method, url, *args, **kwargs):
        _ensure_read_only(method)
        return super().request(method, url, *args, **kwargs)

    def send(self, request, **kwargs):
        # Covers prepared requests, which never pass through request()
        _ensure_read_only(request.method)
        return super().send(request, **kwargs)

    def post(self, url, *args, **kwargs):
        _ensure_read_only("POST")

    def put(self, url, *args, **kwargs):
        _ensure_read_only("PUT")

    def patch(self, url, *args, **kwargs):
        _ensure_read_only("PATCH")

    def delete(self, url, *args, **kwargs):
        _ensure_read_only("DELETE")


class AsanaApiClient:
    """Low-level Asana API client.

    Responsibilities:
    - Session management (Bearer token auth)
    - Rate limiting and retries (shared by all threads)
    - Pagination (follow next_page.offset tokens)
    - Error handling (log + raise ``AsanaApiError``)
    - Attachment downloading (streaming with deduplication)

    Not responsible for:
    - Markdown formatting
    - File system operations (except attachment download streaming)
    - Export state management
    """

    def __init__(
        self,
        token: str,
        requests_per_minute: int = RATE_LIMIT_REQUESTS_PER_MINUTE,
        field_details: bool = False,
        dependencies: bool = False,
    ) -> None:
        """Initialise with an Asana Personal Access Token.

        Args:
            token: Asana PAT (starts with ``1/``).
            requests_per_minute: Global rate limit for this client.
            field_details: Also request the typed values of custom fields.
            dependencies: Also request what tasks depend on.
        """
        fields = [MIGRATE_FIELD_OPT_FIELDS] if field_details else []
        self._subtask_fields = ",".join([SUBTASK_OPT_FIELDS, *fields])
        if dependencies:
            fields.append(DEPENDENCY_OPT_FIELDS)
        self._task_fields = ",".join([TASK_OPT_FIELDS, *fields])
        self._limiter = RateLimiter(requests_per_minute, MAX_CONCURRENT_REQUESTS)
        self._stats = {"requests": 0, "retries": 0, "rate_limited": 0}
        self._stats_lock = threading.Lock()
        self._token = token
        # requests.Session is not thread-safe: one pair of sessions per thread
        self._local = threading.local()
        # Cached after the first call to get_workspace_id()
        self._workspace_id: Optional[str] = None

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------

    @property
    def _session(self) -> ReadOnlySession:
        """This thread's authenticated session for the Asana API."""
        if not hasattr(self._local, "session"):
            session = ReadOnlySession()
            session.headers.update(
                {
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/json",
                }
            )
            self._local.session = session
        return self._local.session

    @property
    def _download_session(self) -> ReadOnlySession:
        """This thread's session without token: attachments live elsewhere."""
        if not hasattr(self._local, "download_session"):
            self._local.download_session = ReadOnlySession()
        return self._local.download_session

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @property
    def stats(self) -> Dict[str, int]:
        """Counters: requests sent, retries and 429 responses."""
        with self._stats_lock:
            return dict(self._stats)

    def _count(self, key: str) -> None:
        with self._stats_lock:
            self._stats[key] += 1

    def _send_with_retry(
        self,
        session: ReadOnlySession,
        method: str,
        url: str,
        label: str,
        **kwargs: Any,
    ) -> requests.Response:
        """Send one request, retrying transient errors.

        *label* names the request in logs and errors.  URLs are never logged
        because download URLs carry signatures.

        Raises:
            AsanaAuthError: 401 from Asana itself.
            AsanaApiError:  Any other final failure.
        """
        attempt = 0
        while True:
            attempt += 1
            status: Optional[int] = None
            retry_after: Optional[str] = None
            try:
                with self._limiter.slot():
                    self._count("requests")
                    response = session.request(method, url, **kwargs)
                status = response.status_code
                if status in _RETRY_STATUSES:
                    retry_after = response.headers.get("Retry-After")
                    problem = f"HTTP {status}"
                    response.close()
                else:
                    response.raise_for_status()
                    return response
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
                problem = type(exc).__name__
            except requests.exceptions.RequestException as exc:
                self._fail(session, label, exc, status)

            if status == 429:
                self._count("rate_limited")
            if attempt >= RETRY_MAX_ATTEMPTS:
                message = f"{label}: {problem} after {attempt} attempts"
                logger.error("API request failed: %s", message)
                raise AsanaApiError(message, label, status)

            wait = self._retry_wait(retry_after, attempt)
            self._count("retries")
            logger.warning(
                "%s on %s (attempt %d/%d). Retrying in %.1fs.",
                problem, label, attempt, RETRY_MAX_ATTEMPTS, wait,
            )
            if status == 429:
                self._limiter.pause(wait)  # slows down every thread
            else:
                self._limiter.sleep(wait)

    def _fail(
        self,
        session: ReadOnlySession,
        label: str,
        exc: requests.exceptions.RequestException,
        status: Optional[int],
    ) -> None:
        """Log and raise the error for a request that must not be retried."""
        response = getattr(exc, "response", None)
        if status is None and response is not None:
            status = response.status_code
        detail = f"HTTP {status}" if status else type(exc).__name__
        if response is not None:
            try:
                detail += f" ({response.json()['errors'][0]['message']})"
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                pass
        message = f"{label}: {detail}"
        logger.error("API request failed: %s", message)
        # 403 concerns a single resource; third-party storage says nothing
        is_auth = status == 401 and session is self._session
        error = AsanaAuthError if is_auth else AsanaApiError
        raise error(message, label, status if isinstance(status, int) else None)

    @staticmethod
    def _retry_wait(retry_after: Optional[str], attempt: int) -> float:
        if retry_after:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass
        backoff = RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
        return min(RETRY_BACKOFF_MAX, backoff * random.uniform(0.8, 1.2))

    def _api_request(
        self,
        endpoint: str,
        method: str = "GET",
        params: Optional[Dict[str, Any]] = None,
    ) -> Any:
        """Make a single API request and return the parsed JSON.

        Args:
            endpoint: Path relative to the API base URL (e.g. ``"users/me"``).
            method:   ``"GET"`` (default) or ``"HEAD"``.
            params:   URL query parameters.

        Raises:
            AsanaWriteBlockedError: For any method that is not read-only.
            AsanaApiError: When the request fails for good.
        """
        _ensure_read_only(method)
        response = self._send_with_retry(
            self._session,
            method,
            f"{ASANA_BASE_URL}/{endpoint}",
            label=endpoint,
            params=params,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        try:
            return response.json()
        except ValueError as exc:
            raise AsanaApiError(f"{endpoint}: invalid JSON response", endpoint) from exc

    def _get_paginated(
        self, endpoint: str, params: Optional[Dict[str, Any]] = None
    ) -> List[Dict]:
        """Collect all pages of results from a paginated endpoint.

        Args:
            endpoint: API path (e.g. ``"projects"``).
            params:   Base query parameters (``limit`` is added automatically).

        Returns:
            Flat list of all result dicts across all pages.

        Raises:
            AsanaApiError: If any page fails; partial lists are never returned.
        """
        results: List[Dict] = []
        params = dict(params or {})
        params["limit"] = PAGE_SIZE_MAX

        while True:
            response = self._api_request(endpoint, params=params)
            if not response or "data" not in response:
                raise AsanaApiError(f"{endpoint}: response without data", endpoint)

            results.extend(response["data"])

            next_page = response.get("next_page")
            if not next_page or not next_page.get("offset"):
                break

            params["offset"] = next_page["offset"]
            logger.debug("Fetching more results for %s (offset token present)", endpoint)

        return results

    # ------------------------------------------------------------------
    # Read endpoints
    # ------------------------------------------------------------------

    def _get_data(self, endpoint: str, params: Optional[Dict[str, Any]] = None) -> Dict:
        response = self._api_request(endpoint, params=params)
        if not response or "data" not in response:
            raise AsanaApiError(f"{endpoint}: response without data", endpoint)
        return response["data"]

    def get_user_info(self) -> Dict:
        """Return the authenticated user object."""
        return self._get_data(
            "users/me", {"opt_fields": "name,email,workspaces,workspaces.name"}
        )

    def get_workspaces(self) -> List[Dict]:
        """Return the workspaces of the authenticated user."""
        return self.get_user_info().get("workspaces") or []

    def use_workspace(self, workspace_id: str) -> None:
        self._workspace_id = workspace_id

    def get_workspace_id(self) -> Optional[str]:
        """Return the selected workspace GID (default: the first one).

        The result is cached after the first successful call.
        """
        if not self._workspace_id:
            workspaces = self.get_workspaces()
            if workspaces:
                self._workspace_id = workspaces[0].get("gid")
                logger.debug("Using workspace: %s", workspaces[0].get("name"))
        return self._workspace_id

    def get_projects(self, archived: bool = False) -> List[Dict]:
        """Return the archived or the non-archived projects of the workspace."""
        logger.info("Fetching %sprojects...", "archived " if archived else "all ")
        workspace_id = self.get_workspace_id()
        if not workspace_id:
            raise AsanaApiError("Could not determine workspace ID.", "users/me")
        projects = self._get_paginated(
            "projects",
            {
                "workspace": workspace_id,
                "archived": "true" if archived else "false",
                "opt_fields": "name,notes,created_at,modified_at,owner.name,members.name",
            },
        )
        logger.info("Found %d projects.", len(projects))
        return projects

    def get_status_updates(self, project_id: str) -> List[Dict]:
        """Return the status updates of a project."""
        return self._get_paginated(
            "status_updates",
            {
                "parent": project_id,
                "opt_fields": "title,text,status_type,created_at,created_by.name",
            },
        )

    def get_my_tasks(self) -> List[Dict]:
        """Return the tasks in the user's "My Tasks" list."""
        task_list = self._get_data(
            "users/me/user_task_list", {"workspace": self.get_workspace_id()}
        )
        return self._get_paginated(
            f"user_task_lists/{task_list['gid']}/tasks",
            {"opt_fields": self._task_fields},
        )

    def get_project_tasks(self, project_id: str) -> List[Dict]:
        """Return all tasks (with full opt_fields) for *project_id*."""
        return self._get_paginated(
            f"projects/{project_id}/tasks",
            {"opt_fields": self._task_fields},
        )

    def get_task_details(self, task_id: str) -> Optional[Dict]:
        """Return the full task object, or ``None`` if the task no longer exists."""
        try:
            return self._get_data(f"tasks/{task_id}", {"opt_fields": self._task_fields})
        except AsanaApiError as exc:
            if exc.status == 404:
                return None
            raise

    def get_task_stories(
        self, task_id: str, include_history: bool = False
    ) -> List[Dict]:
        """Return comments and attachment events, optionally all other stories."""
        stories = self._get_paginated(
            f"tasks/{task_id}/stories",
            {"opt_fields": STORY_OPT_FIELDS},
        )
        if include_history:
            return stories
        return [s for s in stories if story_kind(s)]

    def get_task_attachments(self, task_id: str) -> List[Dict]:
        """Return the attachments of a task (they are no field of the task)."""
        return self._get_paginated(
            "attachments", {"parent": task_id, "opt_fields": "name"}
        )

    def get_task_subtasks(self, task_id: str) -> List[Dict]:
        """Return direct subtasks of *task_id*."""
        return self._get_paginated(
            f"tasks/{task_id}/subtasks",
            {"opt_fields": self._subtask_fields},
        )

    def get_project_sections(self, project_id: str) -> List[Dict]:
        """Return all sections in *project_id*."""
        return self._get_paginated(
            f"projects/{project_id}/sections",
            {"opt_fields": "gid,name,created_at"},
        )

    def get_attachment_details(self, attachment_id: str) -> Dict:
        """Return full metadata for *attachment_id*."""
        return self._get_data(
            f"attachments/{attachment_id}",
            {"opt_fields": "name,host,download_url,view_url,permanent_url,size,created_at"},
        )

    # ------------------------------------------------------------------
    # Attachment download
    # ------------------------------------------------------------------

    def download_attachment(
        self,
        attachment: Dict,
        project_folder: Path,
        allocate: Callable[[Path], Path] = ensure_unique_path,
    ) -> Union[Path, ExternalLink, None]:
        """Download *attachment* to *project_folder*/attachments/ and return
        the file path.  Data goes to ``<name>.part`` first.

        Args:
            attachment:   Minimal attachment dict (must contain ``"gid"``).
            project_folder: Root folder of the project being exported.
            allocate:     Turns the wanted path into a free one.  Deduplication
                          across runs is the caller's job.

        Returns:
            Path of the complete file, an ``ExternalLink`` for files hosted
            outside Asana, or ``None`` if the attachment has no GID.

        Raises:
            AsanaApiError: If the attachment could not be downloaded.
        """
        attachment_id = attachment.get("gid")
        if not attachment_id:
            return None

        details = self.get_attachment_details(attachment_id)
        label = f"attachment {attachment_id}"

        host = details.get("host")
        if host and host != "asana":
            return ExternalLink(
                name=details.get("name") or f"attachment_{attachment_id}",
                url=details.get("view_url") or details.get("permanent_url") or "",
                host=host,
            )

        url = details.get("download_url")
        if not url:
            raise AsanaApiError(f"{label}: no download URL", label)

        attachments_folder = project_folder / "attachments"
        attachments_folder.mkdir(parents=True, exist_ok=True)

        filename = details.get("name") or f"attachment_{attachment_id}"
        filename = self._resolve_filename(filename, attachment_id, url)
        filename = sanitize_filename(filename) or f"attachment_{attachment_id}"

        file_path = allocate(attachments_folder / filename)

        logger.debug("Downloading attachment: %s", filename)
        response = self._download_with_retry(url, label)
        part = file_path.with_name(file_path.name + ".part")
        try:
            with open(part, "wb") as f:
                for chunk in response.iter_content(chunk_size=ATTACHMENT_CHUNK_SIZE):
                    if chunk:
                        f.write(chunk)
            expected, actual = details.get("size"), part.stat().st_size
            if expected is not None and actual != expected:
                raise AsanaApiError(
                    f"{label}: got {actual} of {expected} bytes", label
                )
            existing = self._identical_file(attachments_folder / filename, part)
            if existing:
                return existing  # e.g. after the state was rebuilt
            os.replace(part, file_path)
        except (OSError, requests.exceptions.RequestException) as exc:
            raise AsanaApiError(f"{label}: {type(exc).__name__}", label) from exc
        finally:
            if part.exists():
                safe_delete(part, dry_run=False, expendable=True)

        logger.info("Downloaded: %s (%d bytes)", filename, actual)
        return file_path

    @staticmethod
    def _identical_file(wanted: Path, part: Path) -> Optional[Path]:
        """Return an already downloaded file with the same name and content."""
        candidate, counter = wanted, 0
        while candidate.is_file():
            if filecmp.cmp(candidate, part, shallow=False):
                return candidate
            counter += 1
            candidate = wanted.with_name(f"{wanted.stem}_{counter}{wanted.suffix}")
        return None

    def _resolve_filename(self, filename: str, attachment_id: str, url: str) -> str:
        """Determine a filename for an attachment, using URL or Content-Type as fallback."""
        if filename and "." in filename:
            return filename

        # Try URL path component
        parsed = urlparse(url)
        url_part = parsed.path.split("/")[-1] if parsed.path else ""
        if url_part and "." in url_part:
            return url_part

        # HEAD request to infer content-type
        try:
            head = self._head_with_retry(url)
            content_type = head.headers.get("content-type", "")
            for ct, ext in CONTENT_TYPE_MAP.items():
                if ct in content_type:
                    return f"{attachment_id}{ext}"
        except Exception as exc:
            logger.debug("Could not determine extension for %s: %s", attachment_id, exc)

        return f"attachment_{attachment_id}.bin"

    def _session_for(self, url: str) -> ReadOnlySession:
        """Return the authenticated session only for HTTPS URLs on Asana."""
        parsed = urlparse(url)
        if parsed.scheme == "https" and parsed.hostname == _ASANA_HOST:
            return self._session
        return self._download_session

    def _download_with_retry(
        self, url: str, label: str = "attachment download"
    ) -> requests.Response:
        return self._send_with_retry(
            self._session_for(url),
            "GET",
            url,
            label=label,
            stream=True,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

    def _head_with_retry(self, url: str) -> requests.Response:
        return self._send_with_retry(
            self._session_for(url),
            "HEAD",
            url,
            label="attachment type check",
            timeout=HEAD_REQUEST_TIMEOUT,
            allow_redirects=True,
        )
