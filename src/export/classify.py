"""
Is an Asana task a to-do or a piece of knowledge?
"""

from typing import Dict, Iterable

TASK = "task"
NOTE = "note"


def classify(
    task: Dict,
    project_names: Iterable[str],
    note_projects: Iterable[str],
    task_projects: Iterable[str],
    min_chars: int,
) -> str:
    """Return ``"note"`` or ``"task"``.

    Rules for whole projects win (*project_names* are the names of the project
    holding the file).  Otherwise a note is an open entry without dates and
    subtasks but with a long description.
    """
    names = {n.casefold() for n in project_names if n}
    if names & {n.casefold() for n in note_projects}:
        return NOTE
    if names & {n.casefold() for n in task_projects}:
        return TASK
    dated = any(task.get(k) for k in ("due_on", "due_at", "start_on", "start_at"))
    if dated or task.get("num_subtasks") or task.get("completed"):
        return TASK
    return NOTE if len((task.get("notes") or "").strip()) >= min_chars else TASK
