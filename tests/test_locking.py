"""Unit tests for file locking (C-3.8, C-2.8)."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from droid_rag.config import Config
from droid_rag.locking import IndexLock


@pytest.mark.unit
class TestIndexLock:
    def test_acquires_and_releases_lock(self, tmp_path: Path) -> None:
        cfg = Config(lock_file_path="indexing.lock", project_path=str(tmp_path))
        with IndexLock(cfg, tmp_path) as lock:
            assert lock is not None
            # Lock file should exist
            assert (tmp_path / "indexing.lock").exists()

    def test_second_process_skips(self, tmp_path: Path) -> None:
        """Second process should detect lock, skip, and log warning (AC-5.4.1)."""
        cfg = Config(lock_file_path="indexing.lock", project_path=str(tmp_path))

        results: list[bool] = []

        def try_lock() -> None:
            with IndexLock(cfg, tmp_path) as lock:
                results.append(lock is not None)

        # First lock
        with IndexLock(cfg, tmp_path) as lock1:
            assert lock1 is not None

            # Second attempt in another thread
            t = threading.Thread(target=try_lock)
            t.start()
            t.join(timeout=5)

        # The second attempt should have gotten None
        assert len(results) == 1
        assert results[0] is False

    def test_lock_released_after_context(self, tmp_path: Path) -> None:
        """After exiting context, lock should be available again."""
        cfg = Config(lock_file_path="indexing.lock", project_path=str(tmp_path))

        with IndexLock(cfg, tmp_path) as lock1:
            assert lock1 is not None

        # Should be able to acquire again
        with IndexLock(cfg, tmp_path) as lock2:
            assert lock2 is not None

    def test_lock_released_on_exception(self, tmp_path: Path) -> None:
        """Lock should be released even if an exception occurs."""
        cfg = Config(lock_file_path="indexing.lock", project_path=str(tmp_path))

        with pytest.raises(ValueError):
            with IndexLock(cfg, tmp_path) as lock:
                assert lock is not None
                raise ValueError("test error")

        # Should be able to acquire again
        with IndexLock(cfg, tmp_path) as lock2:
            assert lock2 is not None

    def test_creates_lock_dir_if_needed(self, tmp_path: Path) -> None:
        cfg = Config(lock_file_path="subdir/indexing.lock", project_path=str(tmp_path))
        with IndexLock(cfg, tmp_path) as lock:
            assert lock is not None
            assert (tmp_path / "subdir" / "indexing.lock").exists()
