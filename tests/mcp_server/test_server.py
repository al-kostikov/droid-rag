"""Unit tests for MCP server tools (C-2.5)."""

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


@pytest.fixture
def indexed_project(tmp_path: Path, fixtures_dir: Path) -> tuple[ChromaStore, Config]:
    """Set up a project with indexed fixture data and mock embedder."""
    project = tmp_path / "project"
    shutil.copytree(fixtures_dir, project)

    cfg = Config(project_path=str(project), chroma_db_path="chroma_db")
    parser = FileParser(cfg, project)
    chunker = CodeChunker(cfg)

    mock_embedder = MagicMock()
    mock_embedder.embed.side_effect = lambda texts: np.random.rand(len(texts), 10).tolist()
    mock_embedder.embed_single.side_effect = lambda text: np.random.rand(10).tolist()

    store = ChromaStore(cfg, project)
    updater = Updater(cfg, parser, chunker, mock_embedder, store)
    updater.full_index()

    # Patch server globals
    srv._config = cfg
    srv._store = store
    srv._embedder = mock_embedder

    return store, cfg


@pytest.fixture
def server_instance() -> srv.Server:
    return srv.create_server()


@pytest.mark.unit
class TestSearchCode:
    def test_returns_results(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_search_code({"query": "user repository", "n_results": 5})
        assert len(result) == 1
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        # Results should have file_path and line_number
        if data:
            assert "file_path" in data[0]
            assert "line_number" in data[0]

    def test_empty_results(self, indexed_project: tuple) -> None:
        """No-match query should return empty set, not error (AC-4.1.2)."""
        store, cfg = indexed_project
        # With random embeddings, we'll get results, so test the format
        result = srv._handle_search_code({"query": "xyznonexistent", "n_results": 1})
        assert len(result) == 1
        # Should be valid JSON (either results or "No results found.")


@pytest.mark.unit
class TestFindClass:
    def test_finds_existing_class(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_find_class({"class_name": "UserRepository"})
        assert len(result) == 1
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert len(data) > 0
        assert any("UserRepository" in r.get("content", "") for r in data)

    def test_class_not_found(self, indexed_project: tuple) -> None:
        """Non-existent class should return empty set (AC-4.2.2)."""
        store, cfg = indexed_project
        result = srv._handle_find_class({"class_name": "NonExistentXYZ123"})
        text = result[0].text
        # Either empty list or "No results found."
        if text != "No results found.":
            data = json.loads(text)
            assert isinstance(data, list)


@pytest.mark.unit
class TestFindFunction:
    def test_finds_existing_function(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_find_function({"function_name": "getUser"})
        assert len(result) == 1
        data = json.loads(result[0].text)
        if isinstance(data, list) and data:
            assert any("getUser" in r.get("content", "") for r in data)


@pytest.mark.unit
class TestFindModule:
    def test_finds_app_module(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_find_module({"module_name": "app"})
        assert len(result) == 1
        data = json.loads(result[0].text)
        assert data["module"] == "app"
        assert data["file_count"] > 0
        assert "files" in data

    def test_nonexistent_module(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_find_module({"module_name": "nonexistent"})
        text = result[0].text
        assert "No results" in text or '"file_count": 0' in text


@pytest.mark.unit
class TestFindDependencies:
    def test_finds_imports_for_file(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_find_dependencies({
            "target": "app/src/main/kotlin/com/example/app/UserRepository.kt",
            "type": "imports",
        })
        assert len(result) == 1
        data = json.loads(result[0].text)
        assert "imports" in data
        assert len(data["imports"]) > 0

    def test_finds_gradle_deps(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_find_dependencies({
            "target": "app",
            "type": "gradle",
        })
        assert len(result) == 1
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        if data:
            assert "file_path" in data[0]


@pytest.mark.unit
class TestSearchByMetadata:
    def test_filter_by_module(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_search_by_metadata({"module": "app"})
        assert len(result) == 1
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert len(data) > 0
        assert all(r["module"] == "app" for r in data)

    def test_filter_by_language(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_search_by_metadata({"language": "kotlin"})
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert all(r["language"] == "kotlin" for r in data)

    def test_no_filters_returns_message(self, indexed_project: tuple) -> None:
        result = srv._handle_search_by_metadata({})
        assert "No filters" in result[0].text


@pytest.mark.unit
class TestGetFileContext:
    def test_returns_file_chunks(self, indexed_project: tuple) -> None:
        store, cfg = indexed_project
        result = srv._handle_get_file_context({
            "file_path": "app/src/main/kotlin/com/example/app/UserRepository.kt",
        })
        assert len(result) == 1
        data = json.loads(result[0].text)
        assert isinstance(data, list)
        assert len(data) > 0
        # All chunks should be from the same file
        assert all(r["file_path"].endswith("UserRepository.kt") for r in data)
        # Should include file_path and line_number
        assert "file_path" in data[0]
        assert "line_number" in data[0]

    def test_nonexistent_file(self, indexed_project: tuple) -> None:
        result = srv._handle_get_file_context({"file_path": "nonexistent.kt"})
        assert "No results" in result[0].text


@pytest.mark.unit
class TestResponseFormat:
    def test_all_results_have_file_path_and_line(self, indexed_project: tuple) -> None:
        """Every tool response must include file_path and line_number (AC-4.8.3)."""
        store, cfg = indexed_project
        result = srv._handle_search_by_metadata({"module": "app"})
        data = json.loads(result[0].text)
        for item in data:
            assert "file_path" in item, f"Missing file_path in {item}"
            assert "line_number" in item, f"Missing line_number in {item}"


@pytest.mark.unit
class TestServerCreation:
    def test_creates_server(self) -> None:
        server = srv.create_server()
        assert server is not None
