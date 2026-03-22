"""Performance benchmarks (C-5.7).

Benchmark full index, single query, and incremental update times.
Targets (extrapolated for 500+ files):
  - Full index: <10 min (AC-6.1)
  - Single query: <3 s (AC-6.3)
  - Incremental update: <30 s (AC-6.2)

All benchmarks use fixture project with mock embedder (no network).
Mark with @pytest.mark.benchmark marker.
"""

from __future__ import annotations

import json
import shutil
import time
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
    """Create a mock embedder with deterministic hash-based embeddings."""
    emb = MagicMock()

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
def bench_project(tmp_path: Path, fixtures_dir: Path) -> tuple[Updater, ChromaStore, Config, MagicMock]:
    """Set up pipeline for benchmarking."""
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


@pytest.mark.benchmark
class TestFullIndexBenchmark:
    def test_full_index_time(self, bench_project: tuple, benchmark) -> None:
        """AC-6.1: Full index should complete quickly.

        Fixture has ~8 files. For 500+ files, extrapolate linearly.
        Target: fixture index < 2s -> 500 files < 125s << 10 min.
        """
        updater, store, cfg, embedder = bench_project

        def do_index():
            store.drop_collection()
            return updater.full_index()

        result = benchmark(do_index)
        assert result > 0


@pytest.mark.benchmark
class TestQueryBenchmark:
    def test_semantic_query_time(self, bench_project: tuple, benchmark) -> None:
        """AC-6.3: Single query response < 3s."""
        updater, store, cfg, embedder = bench_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        def do_query():
            return srv._handle_search_code({"query": "user repository", "n_results": 10})

        result = benchmark(do_query)
        data = json.loads(result[0].text)
        assert len(data) > 0

    def test_find_class_time(self, bench_project: tuple, benchmark) -> None:
        """Benchmark find_class tool response time."""
        updater, store, cfg, embedder = bench_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        def do_find():
            return srv._handle_find_class({"class_name": "UserRepository"})

        result = benchmark(do_find)
        data = json.loads(result[0].text)
        assert len(data) > 0

    def test_metadata_search_time(self, bench_project: tuple, benchmark) -> None:
        """Benchmark metadata search response time."""
        updater, store, cfg, embedder = bench_project
        updater.full_index()

        srv._config = cfg
        srv._store = store
        srv._embedder = embedder

        def do_search():
            return srv._handle_search_by_metadata({"language": "kotlin"})

        result = benchmark(do_search)
        data = json.loads(result[0].text)
        assert len(data) > 0


@pytest.mark.benchmark
class TestIncrementalUpdateBenchmark:
    def test_incremental_update_time(self, bench_project: tuple, benchmark) -> None:
        """AC-6.2: Incremental update < 30s.

        Simulate by deleting one file's chunks and re-adding.
        """
        updater, store, cfg, embedder = bench_project
        updater.full_index()

        project = Path(cfg.project_path)
        target_file = "app/src/main/kotlin/com/example/app/UserRepository.kt"

        def do_update():
            # Simulate incremental: delete + re-add one file
            store.delete_by_file(target_file)
            parser = FileParser(cfg, project)
            chunker = CodeChunker(cfg)
            file_path = project / target_file
            meta = parser.parse_file(file_path)
            chunks = chunker.chunk_file(meta)
            docs = [c.to_chroma_document() for c in chunks]
            embeddings = embedder.embed(docs)
            store.add_chunks(chunks, embeddings)

        benchmark(do_update)
        # Verify file is still indexed
        result = srv._handle_get_file_context({"file_path": target_file})
        assert "No results" not in result[0].text
