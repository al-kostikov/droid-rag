"""Unit tests for Updater (C-2.7)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import git
import numpy as np
import pytest

from droid_rag.config import Config
from droid_rag.indexer.chunker import CodeChunker
from droid_rag.indexer.embedder import Embedder
from droid_rag.indexer.parser import FileParser
from droid_rag.indexer.updater import Updater
from droid_rag.models import Chunk
from droid_rag.storage.chroma_store import ChromaStore


@pytest.fixture
def mock_embedder() -> MagicMock:
    emb = MagicMock(spec=Embedder)
    emb.embed.side_effect = lambda texts: np.random.rand(len(texts), 10).tolist()
    return emb


@pytest.fixture
def updater_with_fixtures(
    tmp_path: Path, fixtures_dir: Path, mock_embedder: MagicMock
) -> tuple[Updater, ChromaStore]:
    """Create an Updater wired to the fixture project with a real ChromaStore."""
    import shutil

    project = tmp_path / "project"
    shutil.copytree(fixtures_dir, project)

    cfg = Config(
        project_path=str(project),
        chroma_db_path="chroma_db",
    )
    parser = FileParser(cfg, project)
    chunker = CodeChunker(cfg)
    store = ChromaStore(cfg, project)
    updater = Updater(cfg, parser, chunker, mock_embedder, store)
    return updater, store


@pytest.mark.unit
class TestFullIndex:
    def test_indexes_all_fixture_files(
        self, updater_with_fixtures: tuple[Updater, ChromaStore], mock_embedder: MagicMock
    ) -> None:
        updater, store = updater_with_fixtures
        count = updater.full_index()
        assert count > 0
        assert store.count == count
        mock_embedder.embed.assert_called()

    def test_empty_project_returns_zero(self, tmp_path: Path, mock_embedder: MagicMock) -> None:
        project = tmp_path / "empty"
        project.mkdir()

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)

        count = updater.full_index()
        assert count == 0
        assert store.count == 0


@pytest.mark.unit
class TestReindex:
    def test_reindex_replaces_data(
        self, updater_with_fixtures: tuple[Updater, ChromaStore]
    ) -> None:
        updater, store = updater_with_fixtures
        count1 = updater.full_index()
        assert count1 > 0

        count2 = updater.reindex()
        assert count2 > 0
        assert store.count == count2


@pytest.mark.unit
class TestIncrementalUpdate:
    @patch("droid_rag.indexer.updater.git.Repo")
    def test_new_files_are_indexed(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        """New files in git diff should be indexed (AC-5.2.1)."""
        project = tmp_path / "project"
        project.mkdir()
        (project / "new_file.kt").write_text("package com.test\nclass NewClass {}")

        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = "new_file.kt"
        mock_repo_class.return_value = mock_repo

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)

        count = updater.incremental_update()
        assert count > 0
        assert store.count > 0

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_deleted_files_are_removed(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        """Deleted files should have their chunks removed (AC-5.2.3)."""
        project = tmp_path / "project"
        project.mkdir()

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)

        # Pre-populate store with a chunk for a file that will be "deleted"
        chunk = Chunk(
            id="deleted.kt:1", content="class Old {}", file_path="deleted.kt",
            line_start=1, line_end=1, module="app", language="kotlin",
            chunk_type="class", file_type=".kt",
        )
        store.add_chunks([chunk], [[0.1] * 10])
        assert store.count == 1

        # Simulate git diff showing deleted.kt changed, but file doesn't exist
        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = "deleted.kt"
        mock_repo_class.return_value = mock_repo

        updater = Updater(cfg, parser, chunker, mock_embedder, store)
        updater.incremental_update()
        assert store.count == 0

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_modified_files_are_updated(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        """Modified files: old chunks removed, new chunks added (AC-5.2.2)."""
        project = tmp_path / "project"
        project.mkdir()

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)

        # Pre-populate with old version
        old_chunk = Chunk(
            id="mod.kt:1", content="class OldVersion {}", file_path="mod.kt",
            line_start=1, line_end=1, module="root", language="kotlin",
            chunk_type="class", file_type=".kt",
        )
        store.add_chunks([old_chunk], [[0.1] * 10])
        assert store.count == 1

        # Write updated file
        (project / "mod.kt").write_text("package com.test\nclass NewVersion {}\nclass Extra {}")

        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = "mod.kt"
        mock_repo_class.return_value = mock_repo

        updater = Updater(cfg, parser, chunker, mock_embedder, store)
        updater.incremental_update()

        # Old chunk gone, new chunks present
        results = store.query_by_metadata({"file_path": "mod.kt"})
        assert len(results) > 0
        assert all("OldVersion" not in r.content for r in results)

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_noop_when_no_supported_files_changed(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        """No-op when only unsupported files changed (AC-5.2.5)."""
        project = tmp_path / "project"
        project.mkdir()

        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = "image.png\ndata.bin"
        mock_repo_class.return_value = mock_repo

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)

        count = updater.incremental_update()
        assert count == 0
        mock_embedder.embed.assert_not_called()

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_noop_when_diff_empty(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        project = tmp_path / "project"
        project.mkdir()

        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = ""
        mock_repo_class.return_value = mock_repo

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)

        count = updater.incremental_update()
        assert count == 0


@pytest.mark.unit
class TestCommitTracking:
    """Tests for .rag/last_indexed_commit persistence (AC-5.5.1–AC-5.5.5)."""

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_full_index_saves_commit(
        self, mock_repo_class: MagicMock, updater_with_fixtures: tuple[Updater, ChromaStore]
    ) -> None:
        """full_index should save HEAD commit hash (AC-5.5.1)."""
        updater, store = updater_with_fixtures
        mock_repo = MagicMock()
        mock_repo.head.commit.hexsha = "abc123def456" * 3 + "abcd"
        mock_repo_class.return_value = mock_repo

        updater.full_index()

        commit_file = Path(updater._config.project_path) / ".rag" / "last_indexed_commit"
        assert commit_file.exists()
        assert commit_file.read_text().strip() == mock_repo.head.commit.hexsha

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_incremental_update_saves_commit(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        """incremental_update should save HEAD commit hash (AC-5.5.2)."""
        project = tmp_path / "project"
        project.mkdir()
        (project / "new_file.kt").write_text("package com.test\nclass NewClass {}")

        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = "new_file.kt"
        mock_repo.head.commit.hexsha = "deadbeef" * 5
        mock_repo.git.cat_file.return_value = "commit"
        mock_repo_class.return_value = mock_repo

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)

        updater.incremental_update()

        commit_file = project / ".rag" / "last_indexed_commit"
        assert commit_file.exists()
        assert commit_file.read_text().strip() == "deadbeef" * 5

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_uses_saved_commit_for_diff(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        """Should use saved commit hash instead of ORIG_HEAD (AC-5.5.1)."""
        project = tmp_path / "project"
        project.mkdir()
        saved_sha = "aabbccdd" * 5

        # Write saved commit
        rag_dir = project / ".rag"
        rag_dir.mkdir(parents=True)
        (rag_dir / "last_indexed_commit").write_text(saved_sha + "\n")

        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = ""
        mock_repo.git.cat_file.return_value = "commit"
        mock_repo_class.return_value = mock_repo

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)

        updater._get_changed_files()

        # Verify diff was called with saved hash, not ORIG_HEAD
        mock_repo.git.diff.assert_called_once_with("--name-only", saved_sha, "HEAD")

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_falls_back_to_orig_head_when_no_saved_commit(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        """Should fall back to ORIG_HEAD when no saved commit file (AC-5.5.5)."""
        project = tmp_path / "project"
        project.mkdir()

        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = ""
        mock_repo_class.return_value = mock_repo

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)

        updater._get_changed_files()

        mock_repo.git.diff.assert_called_once_with("--name-only", "ORIG_HEAD", "HEAD")

    @patch("droid_rag.indexer.updater.git.Repo")
    def test_falls_back_to_orig_head_when_saved_commit_invalid(
        self, mock_repo_class: MagicMock, tmp_path: Path, mock_embedder: MagicMock
    ) -> None:
        """Should fall back to ORIG_HEAD when saved commit is unreachable (AC-5.5.4)."""
        project = tmp_path / "project"
        project.mkdir()

        # Write an invalid commit hash
        rag_dir = project / ".rag"
        rag_dir.mkdir(parents=True)
        (rag_dir / "last_indexed_commit").write_text("invalid_sha_that_does_not_exist\n")

        mock_repo = MagicMock()
        mock_repo.git.diff.return_value = ""
        # cat_file raises for invalid sha
        mock_repo.git.cat_file.side_effect = git.GitCommandError("cat-file", 128)
        mock_repo_class.return_value = mock_repo

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        store = ChromaStore(cfg, project)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)

        updater._get_changed_files()

        # Should have fallen back to ORIG_HEAD
        mock_repo.git.diff.assert_called_once_with("--name-only", "ORIG_HEAD", "HEAD")


@pytest.mark.unit
class TestModuleDeletion:
    def test_handles_deleted_module(self, tmp_path: Path, mock_embedder: MagicMock) -> None:
        """Entire module deletion should remove all its chunks (AC-5.2.4)."""
        project = tmp_path / "project"
        project.mkdir()

        cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
        store = ChromaStore(cfg, project)

        # Pre-populate with chunks from module "feature" that no longer exists
        chunks = [
            Chunk(id="a:1", content="class A {}", file_path="feature/A.kt",
                  line_start=1, line_end=1, module="feature", language="kotlin",
                  chunk_type="class", file_type=".kt"),
            Chunk(id="b:1", content="class B {}", file_path="app/B.kt",
                  line_start=1, line_end=1, module="app", language="kotlin",
                  chunk_type="class", file_type=".kt"),
        ]
        store.add_chunks(chunks, [[0.1] * 10, [0.2] * 10])
        assert store.count == 2

        # Create app module dir with build.gradle but NOT feature module
        (project / "app").mkdir()
        (project / "app" / "build.gradle.kts").write_text("plugins {}")

        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        updater = Updater(cfg, parser, chunker, mock_embedder, store)
        updater._handle_module_deletions()

        # feature module chunks should be gone, app should remain
        assert store.count == 1
        results = store.query_by_metadata({"module": "app"})
        assert len(results) == 1
