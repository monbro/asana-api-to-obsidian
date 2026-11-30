"""
The two ways of exporting.

``mirror`` keeps the vault a copy of Asana.  ``migrate`` makes Obsidian the new
home: the files belong to the user.  Everything that differs between the two is
a field of ``ExportProfile``; no other module asks for the mode by name.
"""

from dataclasses import dataclass
from typing import Optional

from src.export.zones import hashable_text

MIRROR = "mirror"
MIGRATE = "migrate"
MODES = (MIRROR, MIGRATE)


class ModeMismatchError(RuntimeError):
    """The vault was written in another mode: probably the wrong target."""


@dataclass(frozen=True)
class ExportProfile:
    name: str
    default_conflict_policy: str = "overwrite"
    zones: bool = True
    """Files have protected zones; the rest belongs to the tool."""
    people: bool = True
    status_line: bool = True
    details_block: bool = True
    flat_fields: bool = False
    """One property per custom field instead of the ``custom_fields`` map."""
    wikilinks: bool = False
    """Links to exported tasks and projects become wikilinks."""
    dependencies: bool = False
    notes: bool = False
    """Sort entries into ``type: task`` and ``type: note``."""
    tasks_plugin: bool = False
    """Subtasks in the format of the Obsidian Tasks plugin."""
    project_readme_once: bool = False
    project_index: bool = True
    boards: bool = False
    start_page: bool = False
    everything: bool = False
    """Completed tasks and archived projects are exported unless switched off."""
    readable_names: bool = False
    """Filenames for reading; a cut name is kept as an alias."""
    migration_status: bool = False
    """The report says whether everything has arrived."""

    @classmethod
    def for_mode(cls, name: str) -> "ExportProfile":
        if name == MIRROR:
            return cls(name=MIRROR)
        if name == MIGRATE:
            return cls(
                name=MIGRATE,
                default_conflict_policy="skip",
                zones=False,
                people=False,
                status_line=False,
                details_block=False,
                flat_fields=True,
                wikilinks=True,
                dependencies=True,
                notes=True,
                tasks_plugin=True,
                project_readme_once=True,
                project_index=False,
                boards=True,
                start_page=True,
                everything=True,
                readable_names=True,
                migration_status=True,
            )
        raise ValueError(f"unknown mode: {name}")

    def hashable(self, text: str) -> str:
        """Return the part of *text* in which a change counts as a local edit."""
        if self.zones:
            return hashable_text(text)
        return text  # the whole file belongs to the user


def resolve_mode(wanted: Optional[str], stored: Optional[str], rebuild: bool) -> str:
    """Return the mode of this run.

    Without an explicit mode a rebuild keeps the mode the vault had: rewriting
    a migrated vault as a mirror must not happen by accident.

    Raises:
        ModeMismatchError: If the vault belongs to the other mode.
    """
    mode = wanted or (stored if rebuild else None) or MIRROR
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    if stored and stored != mode and not rebuild:
        raise ModeMismatchError(
            f"This vault was exported in mode '{stored}', not '{mode}'. "
            f"Use --mode {stored} or another vault."
        )
    return mode
