"""End-to-end integration tests (C-5.3).

Full pipeline: index fixture project -> query via MCP tools -> verify results.
All tests use tmp_path, no network, no real Android project (C-5.10, C-5.11).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

from droid_rag.config import Config
from droid_rag.indexer.chunker import CodeChunker
from droid_rag.indexer.parser import FileParser
from droid_rag.indexer.updater import Updater
from droid_rag.mcp_server import server as srv
from droid_rag.storage.chroma_store import ChromaStore


def _mock_embedder() -> MagicMock:
    """Create a mock embedder that returns deterministic embeddings."""
    emb = MagicMock()
    # Use hash-based embeddings for deterministic but text-dependent results
    def _embed(texts: list[str]) -> list[list[float]]:
        vecs = []
        for t in texts:
            np.random.seed(hash(t) % (2**31))
            vecs.append(np.random.rand(10).tolist())
        return vecs

    def _embed_single(text: str) -> list[float]:
        np.random.seed(hash(text) % (2**31))
        return np.random.rand(10).tolist()

    emb.embed.side_effect = _embed
    emb.embed_single.side_effect = _embed_single
    return emb


@pytest.fixture
def e2e_project(tmp_path: Path, fixtures_dir: Path) -> tuple[Updater, ChromaStore, Config, MagicMock]:
    """Set up full pipeline with fixtures in tmp_path."""
    project = tmp_path / "project"
    shutil.copytree(fixtures_dir, project)

    cfg = Config(
        project_path=str(project),
        chroma_db_path="chroma_db",
        lock_file_path="indexing.lock",
    )
    parser = FileParser(cfg, project)
    chunker = CodeChunker(cfg)
    embedder = _mock_embedder()
    store = ChromaStore(cfg, project)
    updater = Updater(cfg, parser, chunker, embedder, store)
    return updater, store, cfg, embedder


@pytest.mark.integration
class TestFullPipeline:
    def test_index_and_query_semantic(self, e2e_project: tuple) -> None:
        """Index fixture project, then query via search_code."""
        updater, store, cfg, embedder = e2e_project
        count = updater.full_index()
        assert count > 0

        # Patch MCP server globals
        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_search_code({"query": "user repository", "n_results": 5})
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert len(data) > 0
        # Every result has file_path and line_number
        for item in data:
            assert "file_path" in item
            assert "line_number" in item

    def test_index_and_find_class(self, e2e_project: tuple) -> None:
        """Index then find class by name."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_find_class({"class_name": "UserRepository"})
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert len(data) > 0
        assert any("UserRepository" in r["content"] for r in data)

    def test_index_and_find_function(self, e2e_project: tuple) -> None:
        """Index then find function by name."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_find_function({"function_name": "getUser"})
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert len(data) > 0
        assert any("getUser" in r["content"] for r in data)

    def test_index_and_find_module(self, e2e_project: tuple) -> None:
        """Index then find module structure."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_find_module({"module_name": "app"})
        data = json.loads(result[0].text)
        assert data["module"] == "app"
        assert data["file_count"] > 0

    def test_index_and_get_file_context(self, e2e_project: tuple) -> None:
        """Index then get full file context."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_get_file_context({
            "file_path": "app/src/main/kotlin/com/example/app/UserRepository.kt",
        })
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert len(data) > 0
        # Sorted by line number
        line_numbers = [r["line_number"] for r in data]
        assert line_numbers == sorted(line_numbers)

    def test_index_and_find_dependencies(self, e2e_project: tuple) -> None:
        """Index then find imports for a file."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_find_dependencies({
            "target": "app/src/main/kotlin/com/example/app/UserRepository.kt",
            "type": "imports",
        })
        data = json.loads(result[0].text)
        assert "imports" in data
        assert len(data["imports"]) > 0

    def test_index_and_search_by_metadata(self, e2e_project: tuple) -> None:
        """Index then search by metadata."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_search_by_metadata({"language": "kotlin"})
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert len(data) > 0
        assert all(r["language"] == "kotlin" for r in data)

    def test_all_results_have_paths_and_lines(self, e2e_project: tuple) -> None:
        """AC-4.8.3: every tool result includes file_path and line_number."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        # Test multiple tools
        for tool_call in [
            ("search_code", {"query": "test", "n_results": 3}),
            ("find_class", {"class_name": "UserRepository"}),
            ("get_file_context", {"file_path": "app/src/main/kotlin/com/example/app/UserRepository.kt"}),
            ("search_by_metadata", {"module": "app"}),
        ]:
            name, args = tool_call
            handler = getattr(srv, f"_handle_{name}")
            result = handler(args)
            text = result[0].text
            if text == "No results found.":
                continue
            data = json.loads(text)
            if isinstance(data, list):
                for item in data:
                    assert "file_path" in item, f"{name}: missing file_path"
                    assert "line_number" in item, f"{name}: missing line_number"


@pytest.mark.integration
class TestIncrementalUpdateE2E:
    def test_modify_file_and_update(self, e2e_project: tuple, tmp_path: Path) -> None:
        """Modify fixture, run update, verify index reflects changes."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()
        initial_count = store.count

        project = Path(cfg.project_path)

        # Modify a file
        repo_kt = project / "app" / "src" / "main" / "kotlin" / "com" / "example" / "app" / "UserRepository.kt"
        original = repo_kt.read_text()
        repo_kt.write_text(original + "\nclass NewAddedClass {}\n")

        # Simulate incremental by directly processing the modified file
        # (Can't use git diff since fixture isn't a real tracking repo for incremental)
        store.delete_by_file("app/src/main/kotlin/com/example/app/UserRepository.kt")

        parser = FileParser(cfg, project)
        chunker = CodeChunker(cfg)
        meta = parser.parse_file(repo_kt)
        chunks = chunker.chunk_file(meta)
        docs = [c.to_chroma_document() for c in chunks]
        embeddings = embedder.embed(docs)
        store.add_chunks(chunks, embeddings)

        # Verify new class is indexed
        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_find_class({"class_name": "NewAddedClass"})
        text = result[0].text
        if text != "No results found.":
            data = json.loads(text)
            assert any("NewAddedClass" in r.get("content", "") for r in data)

    def test_delete_file_removes_chunks(self, e2e_project: tuple) -> None:
        """Delete a file's chunks, verify they're gone."""
        updater, store, cfg, embedder = e2e_project
        updater.full_index()

        # Delete all chunks for the Java file
        store.delete_by_file("app/src/main/java/com/example/app/NetworkUtils.java")

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        result = srv._handle_get_file_context({
            "file_path": "app/src/main/java/com/example/app/NetworkUtils.java",
        })
        assert "No results" in result[0].text
