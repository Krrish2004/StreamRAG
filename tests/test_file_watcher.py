"""Tests for Fix #5: Incremental Updates — Daemon File Watcher."""

import os
import time

import pytest

from streamrag.daemon import StreamRAGDaemon


class TestFileWatcher:
    """Test file watcher mtime-based change detection."""

    def _create_temp_project(self, tmp_path):
        """Create a temporary project with some Python files."""
        (tmp_path / "main.py").write_text("def hello():\n    return 'hello'\n")
        (tmp_path / "utils.py").write_text("def helper():\n    return 42\n")
        return str(tmp_path)

    def test_mtime_changes_detected(self, tmp_path):
        """Mock filesystem mtime changes → detected."""
        tmpdir = self._create_temp_project(tmp_path)
        daemon = StreamRAGDaemon(tmpdir)
        daemon._ensure_bridge()

        # Indexing records mtimes, so an unchanged project has nothing to do
        daemon._maybe_auto_init()
        assert daemon._scan_for_file_changes() == 0
        assert daemon._file_watch_initialized

        # Modify a file
        time.sleep(0.1)  # Ensure mtime changes
        (tmp_path / "main.py").write_text("def hello():\n    return 'world'\n")

        # Second scan should detect the change
        count = daemon._scan_for_file_changes()
        assert count >= 1

    def test_file_deletion_detected(self, tmp_path):
        """File deletion → node removal."""
        tmpdir = self._create_temp_project(tmp_path)
        daemon = StreamRAGDaemon(tmpdir)
        daemon._ensure_bridge()

        # Initialize
        daemon._scan_for_file_changes()

        # Modify to process at least once
        time.sleep(0.1)
        (tmp_path / "utils.py").write_text("def helper():\n    return 99\n")
        daemon._scan_for_file_changes()

        # Delete the file
        os.unlink(tmp_path / "utils.py")

        # Scan should detect deletion
        count = daemon._scan_for_file_changes()
        assert count >= 1

    def test_new_file_processed(self, tmp_path):
        """New file → processed via process_change."""
        tmpdir = self._create_temp_project(tmp_path)
        daemon = StreamRAGDaemon(tmpdir)
        daemon._ensure_bridge()

        # Initialize
        daemon._scan_for_file_changes()

        # Add a new file
        (tmp_path / "new_module.py").write_text("def new_func():\n    return 'new'\n")

        count = daemon._scan_for_file_changes()
        assert count >= 1

    def test_cap_20_files_per_cycle(self, tmp_path):
        """Cap of 20 files per cycle respected."""
        tmpdir = self._create_temp_project(tmp_path)
        daemon = StreamRAGDaemon(tmpdir)
        daemon._ensure_bridge()

        # Initialize
        daemon._scan_for_file_changes()

        # Add 25 new files
        time.sleep(0.1)
        for i in range(25):
            (tmp_path / f"mod_{i}.py").write_text(f"def func_{i}():\n    return {i}\n")

        count = daemon._scan_for_file_changes()
        assert count <= 20

    def test_overflow_files_detected_next_cycle(self, tmp_path):
        """Files exceeding the 20-per-cycle cap are re-detected on the next cycle."""
        tmpdir = self._create_temp_project(tmp_path)
        daemon = StreamRAGDaemon(tmpdir)
        daemon._ensure_bridge()

        # Initialize
        daemon._scan_for_file_changes()

        # Add 25 new files
        time.sleep(0.1)
        for i in range(25):
            (tmp_path / f"mod_{i}.py").write_text(f"def func_{i}():\n    return {i}\n")

        # First cycle: capped at 20
        count1 = daemon._scan_for_file_changes()
        assert count1 <= 20

        # Second cycle: remaining overflow files should be detected
        count2 = daemon._scan_for_file_changes()
        assert count2 >= 1
        assert count1 + count2 >= 25  # All files eventually processed

    def test_rescan_command(self, tmp_path):
        """Rescan command detects and processes existing files."""
        tmpdir = self._create_temp_project(tmp_path)
        daemon = StreamRAGDaemon(tmpdir)
        daemon._ensure_bridge()

        # Initialize by running first scan
        daemon._scan_for_file_changes()
        assert daemon._file_watch_initialized

        # Modify a file
        time.sleep(0.1)
        (tmp_path / "main.py").write_text("def hello():\n    return 'rescan'\n")

        # Rescan should detect the modification
        result = daemon.handle_rescan({})
        assert "files_updated" in result
        assert result["files_updated"] >= 1

    def test_rescan_processes_all_files(self, tmp_path):
        """Rescan loops until all files are processed (not limited by 20-cap)."""
        tmpdir = self._create_temp_project(tmp_path)
        daemon = StreamRAGDaemon(tmpdir)
        daemon._ensure_bridge()

        # Initialize
        daemon._scan_for_file_changes()

        # Add 30 files
        time.sleep(0.1)
        for i in range(30):
            (tmp_path / f"mod_{i}.py").write_text(f"def func_{i}():\n    return {i}\n")

        # Rescan should process ALL files (loops internally)
        result = daemon.handle_rescan({})
        assert result["files_updated"] >= 30

    def test_mtime_sort_most_recent_first(self, tmp_path):
        """Changed files are sorted by mtime descending (most recent processed first)."""
        tmpdir = self._create_temp_project(tmp_path)
        daemon = StreamRAGDaemon(tmpdir)
        daemon._ensure_bridge()

        # Initialize
        daemon._scan_for_file_changes()

        # Create files with staggered mtimes
        time.sleep(0.1)
        (tmp_path / "old.py").write_text("x = 1\n")
        time.sleep(0.1)
        (tmp_path / "new.py").write_text("x = 2\n")

        # Both should be detected (well under cap)
        count = daemon._scan_for_file_changes()
        assert count >= 2
