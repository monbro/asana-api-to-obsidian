"""Tests for src.utils.files.PathAllocator."""

from pathlib import Path

from src.utils.files import PathAllocator


def test_allocator_reserves_paths_case_insensitively(tmp_path: Path) -> None:
    allocator = PathAllocator()
    first = allocator.allocate(tmp_path / "Task.md")
    second = allocator.allocate(tmp_path / "task.md")
    assert first.name == "Task.md"
    assert second.name == "task_1.md"


def test_allocator_skips_existing_and_reserved_names(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("x")
    allocator = PathAllocator()
    assert allocator.allocate(tmp_path / "a.md").name == "a_1.md"
    assert allocator.allocate(tmp_path / "index.md").name == "index_1.md"
