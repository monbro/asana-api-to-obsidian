"""Tests for src.export.state.ExportState."""

import json
from pathlib import Path

import pytest

from src.export.state import ExportState, StateCorruptError


class TestExportStateDefaults:
    def test_fresh_vault_returns_default_schema(self, tmp_path: Path) -> None:
        """No state file → all keys initialise to empty defaults."""
        state = ExportState(tmp_path)
        assert state.task_ids() == []
        assert not state.is_attachment_downloaded("att_001")

    def test_corrupt_json_without_backup_raises(self, tmp_path: Path) -> None:
        (tmp_path / ".asana_export_state.json").write_text("{not valid json}", encoding="utf-8")
        with pytest.raises(StateCorruptError):
            ExportState(tmp_path)

    def test_missing_keys_in_old_file_are_filled(self, tmp_path: Path) -> None:
        """Old state files without ``last_sync`` still load correctly."""
        (tmp_path / ".asana_export_state.json").write_text(
            json.dumps({"exported_tasks": {}, "downloaded_attachments": {}}),
            encoding="utf-8",
        )
        state = ExportState(tmp_path)
        # Should not raise; missing keys are filled with defaults
        assert state.task_ids() == []


class TestExportStateRoundTrip:
    def test_save_and_reload(self, tmp_path: Path) -> None:
        """mark_task_exported → save → reload → is_task_exported returns True."""
        state = ExportState(tmp_path)
        state.mark_task_exported("task_abc", "/vault/file.md")
        state.save()

        reloaded = ExportState(tmp_path)
        assert reloaded.is_task_exported("task_abc")

    def test_unknown_task_not_exported(self, tmp_path: Path) -> None:
        state = ExportState(tmp_path)
        assert not state.is_task_exported("nonexistent_task")

    def test_update_last_run_sets_timestamp(self, tmp_path: Path) -> None:
        state = ExportState(tmp_path)
        assert state._data["last_run"] is None
        state.update_last_run()
        assert state._data["last_run"] is not None


class TestExportStateAttachments:
    def test_mark_and_retrieve_attachment(self, tmp_path: Path) -> None:
        state = ExportState(tmp_path)
        state.mark_attachment_downloaded("att_xyz", "attachments/photo.png")
        assert state.is_attachment_downloaded("att_xyz")
        assert state.get_attachment_path("att_xyz") == "attachments/photo.png"

    def test_unknown_attachment_not_downloaded(self, tmp_path: Path) -> None:
        state = ExportState(tmp_path)
        assert not state.is_attachment_downloaded("att_xyz")
        assert state.get_attachment_path("att_xyz") is None


class TestExportStateFromFixture:
    def test_loads_pre_written_state(self, state_file: Path) -> None:  # uses conftest fixture
        state = ExportState(state_file.parent)
        assert state.is_task_exported("task_001")
        assert state.get_attachment_path("att_001") == "attachments/photo.png"


class TestExportStateSafety:
    def _saved(self, vault: Path, *task_ids: str) -> None:
        state = ExportState(vault)
        for task_id in task_ids:
            state.mark_task_exported(task_id, f"{task_id}.md")
            state.save()

    def test_corrupt_state_falls_back_to_backup(self, tmp_path: Path) -> None:
        self._saved(tmp_path, "a", "b")  # .bak holds the state with "a"
        (tmp_path / ".asana_export_state.json").write_text("{broken")

        state = ExportState(tmp_path)
        assert state.is_task_exported("a")

        # Saving must not copy the damaged file over the good backup
        state.save()
        backup = (tmp_path / ".asana_export_state.json.bak").read_text()
        assert "a" in json.loads(backup)["exported_tasks"]

    def test_corrupt_state_and_backup_raises(self, tmp_path: Path) -> None:
        self._saved(tmp_path, "a", "b")
        (tmp_path / ".asana_export_state.json").write_text("{broken")
        (tmp_path / ".asana_export_state.json.bak").write_text("[]")
        with pytest.raises(StateCorruptError):
            ExportState(tmp_path)

    def test_save_is_atomic(self, tmp_path: Path, monkeypatch) -> None:
        self._saved(tmp_path, "a")
        path = tmp_path / ".asana_export_state.json"
        before = path.read_text()
        state = ExportState(tmp_path)
        state.mark_task_exported("b", "b.md")

        def fail(obj, f, **kwargs):
            f.write('{"half')
            raise OSError("disk full")

        monkeypatch.setattr("src.export.state.json.dump", fail)
        with pytest.raises(OSError):
            state.save()
        assert path.read_text() == before

    def test_save_if_due_saves_every_n_tasks(self, tmp_path: Path) -> None:
        state = ExportState(tmp_path)
        results = [state.save_if_due(every_n=3, every_seconds=3600) for _ in range(6)]
        assert results == [False, False, True, False, False, True]
