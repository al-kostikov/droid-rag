"""Incremental update logic (C-2.7)."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import git

from droid_rag.config import Config
from droid_rag.indexer.chunker import CodeChunker
from droid_rag.indexer.embedder import Embedder
from droid_rag.indexer.parser import FileParser
from droid_rag.models import Chunk
from droid_rag.storage.chroma_store import ChromaStore

logger = logging.getLogger(__name__)


class Updater:
    """Handles full indexing and incremental updates of the codebase.

    Incremental update compares HEAD against the last indexed commit (C-2.7).
    Falls back to ORIG_HEAD when no saved commit is available.
    """

    _COMMIT_FILE = ".rag/last_indexed_commit"

    def __init__(
        self,
        config: Config,
        parser: FileParser,
        chunker: CodeChunker,
        embedder: Embedder,
        store: ChromaStore,
    ) -> None:
        self._config = config
        self._parser = parser
        self._chunker = chunker
        self._embedder = embedder
        self._store = store
        self._project_path = Path(config.project_path)

    def full_index(self) -> int:
        """Perform a full indexation of the project.

        Returns the number of chunks indexed.
        """
        files = self._parser.discover_files()
        if not files:
            logger.warning("No indexable files found in %s", self._project_path)
            return 0

        total_files = len(files)
        logger.info("Starting full index of %d files", total_files)
        total_chunks = 0
        start_time = time.monotonic()
        log_interval = max(1, total_files // 100)  # Log every ~1%

        for i, file_path in enumerate(files, start=1):
            meta = self._parser.parse_file(file_path)
            if meta is None:
                continue

            chunks = self._chunker.chunk_file(meta)
            if not chunks:
                continue

            documents = [c.to_chroma_document() for c in chunks]
            embeddings = self._embedder.embed(documents)
            self._store.add_chunks(chunks, embeddings)
            total_chunks += len(chunks)

            if i % log_interval == 0 or i == total_files:
                elapsed = time.monotonic() - start_time
                rate = i / elapsed if elapsed > 0 else 0
                remaining = (total_files - i) / rate if rate > 0 else 0
                logger.info(
                    "Progress: %d/%d files (%.1f%%), %d chunks, %.0f files/s, ETA %.0fs",
                    i, total_files, 100 * i / total_files, total_chunks, rate, remaining,
                )

        elapsed = time.monotonic() - start_time
        logger.info("Full index complete: %d chunks from %d files in %.1fs", total_chunks, total_files, elapsed)
        self._save_head_commit()
        return total_chunks

    def reindex(self) -> int:
        """Drop all data and rebuild the index from scratch.

        Returns the number of chunks indexed.
        """
        logger.info("Dropping existing index for reindex")
        self._store.drop_collection()
        return self.full_index()

    def incremental_update(self) -> int:
        """Incremental update based on git diff ORIG_HEAD HEAD (C-2.7).

        Determines changed files, removes stale chunks, and adds new ones.
        Returns the number of new chunks added.
        """
        changed_files = self._get_changed_files()
        if not changed_files:
            logger.info("No supported files changed, incremental update is a no-op")
            return 0

        logger.info("Incremental update: %d changed files", len(changed_files))

        # Determine which files are new/modified vs deleted
        new_or_modified: list[Path] = []
        deleted: list[str] = []

        for rel_path in changed_files:
            abs_path = self._project_path / rel_path
            if abs_path.exists() and self._parser.is_supported(abs_path):
                new_or_modified.append(abs_path)
                # Delete old chunks for modified files
                self._store.delete_by_file(rel_path)
            else:
                # File was deleted or is unsupported now
                self._store.delete_by_file(rel_path)
                deleted.append(rel_path)

        if deleted:
            logger.info("Removed chunks for %d deleted files", len(deleted))

        # Handle module deletions: check if any indexed modules no longer exist
        self._handle_module_deletions()

        # Index new/modified files
        total_chunks = 0
        total_modified = len(new_or_modified)
        for i, file_path in enumerate(new_or_modified, start=1):
            meta = self._parser.parse_file(file_path)
            if meta is None:
                continue

            chunks = self._chunker.chunk_file(meta)
            if not chunks:
                continue

            documents = [c.to_chroma_document() for c in chunks]
            embeddings = self._embedder.embed(documents)
            self._store.add_chunks(chunks, embeddings)
            total_chunks += len(chunks)

            if total_modified > 10 and (i % max(1, total_modified // 10) == 0 or i == total_modified):
                logger.info("Incremental progress: %d/%d files", i, total_modified)

        logger.info("Incremental update complete: %d new chunks, %d deleted files", total_chunks, len(deleted))
        self._save_head_commit()
        return total_chunks

    def _get_changed_files(self) -> list[str]:
        """Get list of changed files since last indexed commit.

        Strategy:
        1. Read saved commit hash from .rag/last_indexed_commit (reliable).
        2. Fall back to ORIG_HEAD (set by git during merge/pull).
        3. If neither is available, return empty list.
        """
        try:
            repo = git.Repo(self._project_path)
        except (git.InvalidGitRepositoryError, git.NoSuchPathError):
            logger.warning("No git repo at %s, cannot determine changed files", self._project_path)
            return []

        base_ref = self._read_last_indexed_commit()
        if base_ref:
            logger.info("Using saved commit %s as diff base", base_ref[:12])
        else:
            base_ref = "ORIG_HEAD"
            logger.info("No saved commit found, falling back to ORIG_HEAD")

        try:
            diff_output = repo.git.diff("--name-only", base_ref, "HEAD")
        except git.GitCommandError as e:
            logger.warning("git diff %s HEAD failed: %s", base_ref, e)
            return []

        if not diff_output.strip():
            return []

        all_files = diff_output.strip().split("\n")

        # Filter to supported extensions only
        supported = []
        for rel_path in all_files:
            path = self._project_path / rel_path
            if self._parser.is_supported(path) and not self._parser.should_skip(path):
                supported.append(rel_path)

        return supported

    def _save_head_commit(self) -> None:
        """Save current HEAD commit hash to .rag/last_indexed_commit."""
        try:
            repo = git.Repo(self._project_path)
            head_sha = repo.head.commit.hexsha
            commit_file = self._project_path / self._COMMIT_FILE
            commit_file.parent.mkdir(parents=True, exist_ok=True)
            commit_file.write_text(head_sha + "\n")
            logger.info("Saved last indexed commit: %s", head_sha[:12])
        except Exception as e:
            logger.warning("Failed to save last indexed commit: %s", e)

    def _read_last_indexed_commit(self) -> str | None:
        """Read the saved commit hash, or return None if not available."""
        commit_file = self._project_path / self._COMMIT_FILE
        if not commit_file.exists():
            return None
        try:
            sha = commit_file.read_text().strip()
            if sha:
                # Verify the commit exists in the repo
                repo = git.Repo(self._project_path)
                repo.git.cat_file("-t", sha)
                return sha
        except (git.GitCommandError, Exception) as e:
            logger.warning("Saved commit %s is invalid or unreachable: %s", sha, e)
        return None

    def _handle_module_deletions(self) -> None:
        """Remove chunks for modules whose build.gradle no longer exists (AC-5.2.4)."""
        indexed_modules = self._store.get_all_modules()

        for module in indexed_modules:
            if module == "root":
                continue

            module_dir = self._project_path / module
            has_gradle = (
                (module_dir / "build.gradle").exists()
                or (module_dir / "build.gradle.kts").exists()
            )
            if not module_dir.exists() or not has_gradle:
                logger.info("Module '%s' no longer exists, removing its chunks", module)
                self._store.delete_by_module(module)
