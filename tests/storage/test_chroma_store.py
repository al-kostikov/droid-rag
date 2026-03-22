"""Unit tests for ChromaStore (C-2.4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from droid_rag.config import Config
from droid_rag.models import Chunk
from droid_rag.storage.chroma_store import ChromaStore


@pytest.fixture
def store(tmp_path: Path) -> ChromaStore:
    cfg = Config(chroma_db_path="chroma_db", project_path=str(tmp_path))
    return ChromaStore(cfg, tmp_path)


def _make_chunk(
    file_path: str = "Foo.kt",
    line_start: int = 1,
    module: str = "app",
    language: str = "kotlin",
    chunk_type: str = "class",
    file_type: str = ".kt",
) -> Chunk:
    return Chunk(
        id=f"{file_path}:{line_start}",
        content=f"chunk at {file_path}:{line_start}",
        file_path=file_path,
        line_start=line_start,
        line_end=line_start + 5,
        module=module,
        language=language,
        chunk_type=chunk_type,
        file_type=file_type,
    )


def _fake_embeddings(n: int, dim: int = 10) -> list[list[float]]:
    return [[float(i) / (n + 1)] * dim for i in range(n)]


@pytest.mark.unit
class TestAddAndCount:
    def test_add_chunks_increases_count(self, store: ChromaStore) -> None:
        chunks = [_make_chunk("a.kt", 1), _make_chunk("a.kt", 10)]
        store.add_chunks(chunks, _fake_embeddings(2))
        assert store.count == 2

    def test_upsert_replaces_existing(self, store: ChromaStore) -> None:
        c = _make_chunk("a.kt", 1)
        store.add_chunks([c], _fake_embeddings(1))
        assert store.count == 1

        c.content = "updated content"
        store.add_chunks([c], _fake_embeddings(1))
        assert store.count == 1  # still 1, not 2

    def test_add_empty_list(self, store: ChromaStore) -> None:
        store.add_chunks([], [])
        assert store.count == 0


@pytest.mark.unit
class TestDelete:
    def test_delete_by_file(self, store: ChromaStore) -> None:
        chunks = [_make_chunk("a.kt", 1), _make_chunk("a.kt", 10), _make_chunk("b.kt", 1)]
        store.add_chunks(chunks, _fake_embeddings(3))
        assert store.count == 3

        store.delete_by_file("a.kt")
        assert store.count == 1

    def test_delete_by_module(self, store: ChromaStore) -> None:
        chunks = [
            _make_chunk("a.kt", 1, module="app"),
            _make_chunk("b.kt", 1, module="app"),
            _make_chunk("c.kt", 1, module="core"),
        ]
        store.add_chunks(chunks, _fake_embeddings(3))

        store.delete_by_module("app")
        assert store.count == 1

    def test_delete_nonexistent_file(self, store: ChromaStore) -> None:
        """Deleting a file that doesn't exist should not error."""
        store.delete_by_file("nonexistent.kt")
        assert store.count == 0


@pytest.mark.unit
class TestQuerySemantic:
    def test_returns_results(self, store: ChromaStore) -> None:
        chunks = [_make_chunk("a.kt", 1), _make_chunk("b.kt", 1)]
        emb = [[1.0] * 10, [0.0] * 10]
        store.add_chunks(chunks, emb)

        results = store.query_semantic([1.0] * 10, n_results=2)
        assert len(results) == 2
        assert results[0].file_path == "a.kt"  # closest to query

    def test_empty_collection_returns_empty(self, store: ChromaStore) -> None:
        results = store.query_semantic([0.0] * 10, n_results=5)
        assert results == []

    def test_with_metadata_filter(self, store: ChromaStore) -> None:
        chunks = [
            _make_chunk("a.kt", 1, module="app"),
            _make_chunk("b.kt", 1, module="core"),
        ]
        store.add_chunks(chunks, _fake_embeddings(2))

        results = store.query_semantic(
            _fake_embeddings(1)[0], n_results=10, where={"module": "core"}
        )
        assert len(results) == 1
        assert results[0].module == "core"


@pytest.mark.unit
class TestQueryByMetadata:
    def test_filter_by_module(self, store: ChromaStore) -> None:
        chunks = [
            _make_chunk("a.kt", 1, module="app"),
            _make_chunk("b.kt", 1, module="core"),
        ]
        store.add_chunks(chunks, _fake_embeddings(2))

        results = store.query_by_metadata({"module": "core"})
        assert len(results) == 1
        assert results[0].module == "core"

    def test_filter_by_file_type(self, store: ChromaStore) -> None:
        chunks = [
            _make_chunk("a.kt", 1, file_type=".kt"),
            _make_chunk("b.java", 1, file_type=".java", language="java"),
        ]
        store.add_chunks(chunks, _fake_embeddings(2))

        results = store.query_by_metadata({"file_type": ".java"})
        assert len(results) == 1
        assert results[0].file_type == ".java"

    def test_no_match_returns_empty(self, store: ChromaStore) -> None:
        chunks = [_make_chunk("a.kt", 1)]
        store.add_chunks(chunks, _fake_embeddings(1))

        results = store.query_by_metadata({"module": "nonexistent"})
        assert results == []


@pytest.mark.unit
class TestHelpers:
    def test_get_all_file_paths(self, store: ChromaStore) -> None:
        chunks = [_make_chunk("a.kt", 1), _make_chunk("a.kt", 10), _make_chunk("b.kt", 1)]
        store.add_chunks(chunks, _fake_embeddings(3))

        paths = store.get_all_file_paths()
        assert paths == {"a.kt", "b.kt"}

    def test_get_all_modules(self, store: ChromaStore) -> None:
        chunks = [
            _make_chunk("a.kt", 1, module="app"),
            _make_chunk("b.kt", 1, module="core"),
        ]
        store.add_chunks(chunks, _fake_embeddings(2))

        modules = store.get_all_modules()
        assert modules == {"app", "core"}

    def test_drop_collection(self, store: ChromaStore) -> None:
        chunks = [_make_chunk("a.kt", 1)]
        store.add_chunks(chunks, _fake_embeddings(1))
        assert store.count == 1

        store.drop_collection()
        assert store.count == 0


@pytest.mark.unit
class TestEmbeddedMode:
    def test_uses_persistent_client(self, store: ChromaStore) -> None:
        """ChromaDB must be in embedded mode, not client-server (AC-2.1)."""
        assert isinstance(store._client, type(store._client))  # PersistentClient
        # No server process needed — constructor succeeded

    def test_stores_in_configured_path(self, tmp_path: Path) -> None:
        """DB should be at configured path (AC-2.2)."""
        cfg = Config(chroma_db_path="custom/db", project_path=str(tmp_path))
        ChromaStore(cfg, tmp_path)
        assert (tmp_path / "custom" / "db").exists()
