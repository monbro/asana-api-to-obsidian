"""In-memory stand-in for the Asana API.

``install()`` replaces the transport layer of ``requests``, so the real client
code (including ``ReadOnlySession``) runs and no request can reach a network.
"""

import io
import json
import threading
from fnmatch import fnmatch
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

import requests

API_PREFIX = "/api/1.0/"
DOWNLOAD_HOST = "files.fake-storage.invalid"


class FakeClock:
    """Replacement for the ``time`` module: sleeping only advances the clock."""

    def __init__(self) -> None:
        self.now = 0.0
        self._lock = threading.Lock()

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.now += seconds


class FakeAsana:
    def __init__(self) -> None:
        self.workspaces = [{"gid": "ws1", "name": "Workspace"}]
        self.projects: Dict[str, Dict] = {}
        self.sections: Dict[str, List[Dict]] = {}
        self.tasks: Dict[str, Dict] = {}
        self.stories: Dict[str, List[Dict]] = {}
        self.attachments: Dict[str, Dict] = {}
        self.status_updates: Dict[str, List[Dict]] = {}
        self.my_tasks: List[str] = []
        self.requests: List[Tuple[str, str]] = []
        self.sent_headers: List[Dict[str, str]] = []
        self._rules: List[Dict[str, Any]] = []
        self._lock = threading.RLock()
        self._version = 0
        self._request_count = 0

    # -- setup ----------------------------------------------------------

    def install(self, monkeypatch) -> "FakeAsana":
        fake = self

        def send(adapter, request, **kwargs):
            return fake.handle(request)

        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
        return self

    def _timestamp(self) -> str:
        self._version += 1
        return f"2026-01-01T00:{self._version // 60:02d}:{self._version % 60:02d}.000Z"

    def add_project(self, gid: str, name: str) -> Dict:
        self.projects[gid] = {"gid": gid, "name": name, "members": []}
        self.sections.setdefault(gid, [])
        return self.projects[gid]

    def delete_task_remotely(self, gid: str) -> None:
        """Simulate that the user deleted a task in Asana."""
        self.tasks.pop(gid)

    def add_section(self, project_gid: str, gid: str, name: str) -> None:
        self.sections[project_gid].append({"gid": gid, "name": name})

    def add_task(
        self,
        gid: str,
        name: str,
        projects: Optional[List[str]] = None,
        parent: Optional[str] = None,
        **fields: Any,
    ) -> Dict:
        task = {
            "gid": gid,
            "name": name,
            "notes": "",
            "completed": False,
            "completed_at": None,
            "modified_at": self._timestamp(),
            "projects": list(projects or []),
            "parent": parent,
            "attachments": [],
            **fields,
        }
        self.tasks[gid] = task
        return task

    def update_task(self, gid: str, **fields: Any) -> None:
        self.tasks[gid].update(fields)
        self.tasks[gid]["modified_at"] = self._timestamp()

    def add_comment(self, task_gid: str, text: str) -> None:
        self.stories.setdefault(task_gid, []).append(
            {
                "gid": f"story{self._version}",
                "type": "comment",
                "text": text,
                "created_at": self._timestamp(),
                "created_by": {"name": "Coach"},
            }
        )

    def add_attachment(
        self, task_gid: str, gid: str, name: str, content: bytes = b"data"
    ) -> None:
        self.attachments[gid] = {"gid": gid, "name": name, "content": content}
        self.tasks[task_gid]["attachments"].append({"gid": gid, "name": name})

    def add_external_attachment(
        self, task_gid: str, gid: str, name: str, host: str, view_url: str
    ) -> None:
        """A link to Drive, Dropbox, ...: there is nothing to download."""
        self.attachments[gid] = {
            "gid": gid, "name": name, "host": host, "view_url": view_url, "content": b""
        }
        self.tasks[task_gid]["attachments"].append({"gid": gid, "name": name})

    # -- failure injection ----------------------------------------------

    def _add_rule(self, pattern: str, times: int, after: int = 0, **action: Any) -> None:
        self._rules.append({"pattern": pattern, "times": times, "after": after, **action})

    def fail_with(
        self,
        pattern: str,
        status: int,
        times: int = 1,
        after: int = 0,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        """Answer matching endpoints with *status* (after *after* successes)."""
        self._add_rule(pattern, times, after, status=status, headers=headers or {})

    def raise_timeout(self, pattern: str, times: int = 1) -> None:
        self._add_rule(pattern, times, exception=requests.exceptions.Timeout)

    def raise_on(
        self, pattern: str, exception: type, times: int = 1, after: int = 0
    ) -> None:
        self._add_rule(pattern, times, after, exception=exception)

    def fail_on_page(self, pattern: str, page: int, status: int = 400) -> None:
        self._add_rule(pattern, 10**6, status=status, headers={}, page=page)

    def fail_every(
        self, n: int, status: int, headers: Optional[Dict[str, str]] = None
    ) -> None:
        self._add_rule("*", 10**6, status=status, headers=headers or {}, every=n)

    def clear_failures(self) -> None:
        self._rules.clear()

    # -- inspection -----------------------------------------------------

    def endpoints(self) -> List[str]:
        """Requested API endpoints (without query string)."""
        paths = (urlparse(url).path for _, url in self.requests)
        return [p[len(API_PREFIX):] for p in paths if p.startswith(API_PREFIX)]

    # -- request handling -----------------------------------------------

    def handle(self, request: requests.PreparedRequest) -> requests.Response:
        with self._lock:
            self.requests.append((request.method, request.url))
            self.sent_headers.append(dict(request.headers))
            self._request_count += 1

            parsed = urlparse(request.url)
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            if parsed.hostname == DOWNLOAD_HOST:
                endpoint = "download/" + parsed.path.lstrip("/")
            else:
                endpoint = parsed.path[len(API_PREFIX):]

            failure = self._matching_failure(endpoint, query)
            if failure:
                if "exception" in failure:
                    raise failure["exception"]()
                return self._response(
                    request,
                    failure["status"],
                    json.dumps({"errors": [{"message": "injected"}]}).encode(),
                    failure["headers"],
                )

            if endpoint.startswith("download/"):
                attachment = self.attachments.get(endpoint.split("/")[1])
                if not attachment:
                    return self._response(request, 404, b"")
                return self._response(request, 200, attachment["content"])

            status, body = self._route(endpoint, query)
            return self._response(request, status, json.dumps(body).encode())

    def _matching_failure(self, endpoint: str, query: Dict) -> Optional[Dict]:
        for rule in self._rules:
            if not fnmatch(endpoint, rule["pattern"]):
                continue
            if "page" in rule and self._page_number(query) != rule["page"]:
                continue
            if "every" in rule and self._request_count % rule["every"]:
                continue
            if rule["after"] > 0:
                rule["after"] -= 1
                continue
            if rule["times"] > 0:
                rule["times"] -= 1
                return rule
        return None

    @staticmethod
    def _page_number(query: Dict) -> int:
        return int(query.get("offset", 0)) // int(query.get("limit", 100)) + 1

    @staticmethod
    def _response(
        request: requests.PreparedRequest,
        status: int,
        content: bytes,
        headers: Optional[Dict[str, str]] = None,
    ) -> requests.Response:
        response = requests.Response()
        response.status_code = status
        response.url = request.url
        response.request = request
        response.headers.update(headers or {})
        response.raw = io.BytesIO(content)
        return response

    def _route(self, endpoint: str, query: Dict) -> Tuple[int, Dict]:
        parts = endpoint.split("/")
        not_found = (404, {"errors": [{"message": "Not Found"}]})

        if endpoint == "users/me":
            return 200, {"data": {
                "gid": "me", "name": "Tester", "email": "tester@example.com",
                "workspaces": self.workspaces,
            }}
        if endpoint == "projects":
            archived = query.get("archived") == "true"
            projects = [
                p for p in self.projects.values()
                if bool(p.get("archived")) == archived
                and p.get("workspace", "ws1") == query.get("workspace", "ws1")
            ]
            return 200, self._page(projects, query)
        if endpoint == "status_updates":
            return 200, self._page(self.status_updates.get(query["parent"], []), query)
        if endpoint == "users/me/user_task_list":
            return 200, {"data": {"gid": "utl1"}}
        if endpoint == "user_task_lists/utl1/tasks":
            tasks = [self._public(self.tasks[g], query) for g in self.my_tasks if g in self.tasks]
            return 200, self._page(tasks, query)
        if parts[0] == "projects" and len(parts) == 3:
            gid = parts[1]
            if gid not in self.projects:
                return not_found
            if parts[2] == "tasks":
                tasks = [self._public(t, query) for t in self.tasks.values() if gid in t["projects"]]
                return 200, self._page(tasks, query)
            if parts[2] == "sections":
                return 200, self._page(self.sections[gid], query)
        if parts[0] == "tasks" and len(parts) >= 2:
            gid = parts[1]
            if gid not in self.tasks:
                return not_found
            if len(parts) == 2:
                return 200, {"data": self._public(self.tasks[gid], query)}
            if parts[2] == "subtasks":
                subs = [self._public(t, query) for t in self.tasks.values() if t["parent"] == gid]
                return 200, self._page(subs, query)
            if parts[2] == "stories":
                return 200, self._page(self.stories.get(gid, []), query)
        if endpoint == "attachments":
            task = self.tasks.get(query.get("parent", ""))
            if task is None:
                return not_found
            return 200, self._page(task["attachments"], query)
        if parts[0] == "attachments" and len(parts) == 2 and parts[1] in self.attachments:
            att = self.attachments[parts[1]]
            if "host" in att:
                data = {k: att[k] for k in ("gid", "name", "host", "view_url")}
                return 200, {"data": {**data, "download_url": None}}
            return 200, {
                "data": {
                    "gid": att["gid"],
                    "name": att["name"],
                    "download_url": f"https://{DOWNLOAD_HOST}/{att['gid']}/{att['name']}",
                    "size": att.get("size", len(att["content"])),
                }
            }
        return not_found

    def _dependencies(self, task: Dict, query: Dict) -> Dict:
        """``dependencies``/``dependents`` are opt-in and hold only GIDs.

        A task without a stored "dependencies" key stands for an account whose
        plan does not offer them: the fields are absent.
        """
        wanted = query.get("opt_fields", "")
        result = {}
        if "dependencies" in wanted and "dependencies" in task:
            result["dependencies"] = task["dependencies"]
        dependents = [
            {"gid": other["gid"]} for other in self.tasks.values()
            if any(d["gid"] == task["gid"] for d in other.get("dependencies") or [])
        ]
        if "dependents" in wanted and dependents:
            result["dependents"] = dependents
        return result

    def _public(self, task: Dict, query: Dict) -> Dict:
        """Shape a stored task the way the real API returns it."""
        parent = task["parent"]
        # Like the real API, a task has no "attachments" field
        hidden = ("attachments", "dependencies")
        return {
            **{k: v for k, v in task.items() if k not in hidden},
            **self._dependencies(task, query),
            "parent": {"gid": parent, "name": self.tasks[parent]["name"]} if parent else None,
            "projects": [
                {"gid": p, "name": self.projects[p]["name"]} for p in task["projects"]
            ],
            "num_subtasks": sum(1 for t in self.tasks.values() if t["parent"] == task["gid"]),
        }

    @staticmethod
    def _page(items: List[Dict], query: Dict) -> Dict:
        limit = int(query.get("limit", 100))
        offset = int(query.get("offset", 0))
        end = offset + limit
        next_page = {"offset": str(end)} if end < len(items) else None
        return {"data": items[offset:end], "next_page": next_page}
