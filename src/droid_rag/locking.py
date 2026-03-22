"""File lock for concurrent indexing prevention (C-3.8, C-2.8)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Generator

from filelock import FileLock, Timeout

from droid_rag.config import Config

logger = logging.getLogger(__name__)


def acquire_lock(config: Config, project_path: Path | None = None) -> Generator[FileLock | None, None, None]:
    """Context manager that acquires the indexing lock.

    If the lock is already held by another process, yields None
    and logs a warning (C-2.8, AC-5.4.1).

    Usage::

        with acquire_lock(config) as lock:
            if lock is None:
                return  # another process is indexing
            # ... do indexing ...
    """
    project_root = project_path or Path(config.project_path)
    lock_path = project_root / config.lock_file_path

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(lock_path), timeout=0)

    try:
        lock.acquire()
        logger.debug("Acquired indexing lock: %s", lock_path)
        try:
            yield lock
        except KeyboardInterrupt:
            logger.info("KeyboardInterrupt received, releasing lock and exiting")
            raise
        finally:
            lock.release()
            logger.debug("Released indexing lock: %s", lock_path)
    except Timeout:
        logger.warning(
            "Indexing lock is held by another process (%s). Skipping.",
            lock_path,
        )
        yield None


# Convenience wrapper for use as a context manager
class IndexLock:
    """Context manager wrapper for the indexing file lock."""

    def __init__(self, config: Config, project_path: Path | None = None) -> None:
        self._config = config
        self._project_path = project_path
        self._gen = acquire_lock(config, project_path)
        self.lock: FileLock | None = None

    def __enter__(self) -> FileLock | None:
        self.lock = next(self._gen)
        return self.lock

    def __exit__(self, exc_type: type | None, exc_val: BaseException | None, exc_tb: object) -> bool:
        try:
            next(self._gen)
        except StopIteration:
            pass
        # Re-raise KeyboardInterrupt
        if exc_type is KeyboardInterrupt:
            return False
        return False
