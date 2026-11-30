"""
Keep people out of a migrated vault, and notice people who are not the user.

E-mail addresses are never logged, reported or written.
"""

import threading
from typing import Any, Dict, Iterable, Optional, Set

_PERSON_KEYS = frozenset({
    "assignee", "assignee_status", "followers", "created_by", "completed_by",
    "owner", "members", "people_value", "email",
})
_PERSON_FIELDS = ("assignee", "created_by", "completed_by", "owner")
_PERSON_LISTS = ("followers", "members")


def without_people(value: Any) -> Any:
    """Return a copy of Asana data without anything about persons."""
    if isinstance(value, dict):
        cleaned = {k: without_people(v) for k, v in value.items() if k not in _PERSON_KEYS}
        # The text of a system story names who did it
        if value.get("resource_subtype") == "attachment_added":
            cleaned.pop("text", None)
        return cleaned
    if isinstance(value, list):
        return [without_people(v) for v in value if not _is_people_field(v)]
    return value


def _is_people_field(value: Any) -> bool:
    return isinstance(value, dict) and "people" in (
        value.get("resource_subtype"), value.get("type")
    )


class PeopleCollector:
    """Remember every person seen in a run; thread-safe."""

    def __init__(self, own: Iterable[str]) -> None:
        self._own: Set[str] = {entry.casefold() for entry in own if entry}
        self._seen: Set[tuple] = set()
        self._lock = threading.Lock()

    def allow(self, *entries: Optional[str]) -> None:
        self._own.update(e.casefold() for e in entries if e)

    def add(self, person: Optional[Dict]) -> None:
        person = person or {}
        key = (person.get("name") or "", person.get("email") or "")
        if any(key):
            with self._lock:
                self._seen.add(key)

    def collect(self, item: Dict) -> None:
        """Add the persons of a task, story or project."""
        for field in _PERSON_FIELDS:
            self.add(item.get(field))
        for field in _PERSON_LISTS:
            for person in item.get(field) or []:
                self.add(person)
        for custom in item.get("custom_fields") or []:
            for person in custom.get("people_value") or []:
                self.add(person)

    def foreign(self) -> list:
        """Names of persons who are not one of the user's accounts."""
        with self._lock:
            seen = set(self._seen)
        own_names = {n.casefold() for n, e in seen if n and e.casefold() in self._own}
        known = self._own | own_names
        names = set()
        for name, email in seen:
            if email.casefold() in known and email or name.casefold() in known and name:
                continue
            names.add(name if name and "@" not in name else "(ohne Namen)")
        return sorted(names)
