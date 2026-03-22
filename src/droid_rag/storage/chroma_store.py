"""ChromaDB storage backend (C-2.4)."""

from __future__ import annotations

import logging
from pathlib import Path

import chromadb

from droid_rag.config import Config
from droid_rag.models import Chunk

logger = logging.getLogger(__name__)


class ChromaStore:
    """Manages ChromaDB in embedded mode for chunk storage and retrieval.

    Provides add, delete, and query operations with metadata filtering.
    Uses ChromaDB PersistentClient — no server process (C-2.12).
    """

    def __init__(self, config: Config, project_path: Path | None = None) -> None:
        self._config = config
        project_root = project_path or Path(config.project_path)
        db_path = project_root / config.chroma_db_path
        self._collection_name = config.collection_name

        try:
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(db_path))
            self._collection = self._client.get_or_create_collection(
                name=self._collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            logger.info("ChromaDB initialized at %s, collection '%s'", db_path, self._collection_name)
        except Exception as e:
            logger.error("Failed to initialize ChromaDB at %s: %s", db_path, e)
            raise

    @property
    def count(self) -> int:
        """Return the number of chunks in the collection."""
        return self._collection.count()

    def add_chunks(self, chunks: list[Chunk], embeddings: list[list[float]]) -> None:
        """Batch upsert chunks with their embeddings into ChromaDB."""
        if not chunks:
            return

        ids = [c.id for c in chunks]
        documents = [c.to_chroma_document() for c in chunks]
        metadatas = [c.to_chroma_metadata() for c in chunks]

        # ChromaDB has a batch size limit; upsert in batches
        batch_size = 500
        for i in range(0, len(chunks), batch_size):
            end = min(i + batch_size, len(chunks))
            self._collection.upsert(
                ids=ids[i:end],
                documents=documents[i:end],
                embeddings=embeddings[i:end],
                metadatas=metadatas[i:end],
            )

        logger.info("Upserted %d chunks into ChromaDB", len(chunks))

    def delete_by_file(self, file_path: str) -> None:
        """Delete all chunks for a given file path."""
        self._collection.delete(where={"file_path": file_path})
        logger.debug("Deleted chunks for file: %s", file_path)

    def delete_by_module(self, module: str) -> None:
        """Delete all chunks belonging to a module."""
        self._collection.delete(where={"module": module})
        logger.debug("Deleted chunks for module: %s", module)

    def query_semantic(
        self,
        query_embedding: list[float],
        n_results: int = 10,
        where: dict | None = None,
    ) -> list[Chunk]:
        """Semantic search with optional metadata filters."""
        try:
            kwargs: dict = {
                "query_embeddings": [query_embedding],
                "n_results": min(n_results, self._collection.count() or 1),
            }
            if where:
                kwargs["where"] = where

            results = self._collection.query(**kwargs)
            return self._results_to_chunks(results)
        except Exception as e:
            logger.error("Semantic query failed: %s", e)
            return []

    def query_by_metadata(self, where: dict, limit: int = 50) -> list[Chunk]:
        """Query chunks by metadata filters only."""
        try:
            results = self._collection.get(
                where=where,
                limit=limit,
                include=["documents", "metadatas"],
            )
            return self._get_results_to_chunks(results)
        except Exception as e:
            logger.error("Metadata query failed: %s", e)
            return []

    def _paginated_get_metadatas(self) -> list[dict]:
        """Fetch all metadatas from the collection using pagination to avoid SQLite limits."""
        all_metadatas: list[dict] = []
        batch_size = 5000
        offset = 0
        total = self._collection.count()

        while offset < total:
            results = self._collection.get(
                include=["metadatas"],
                limit=batch_size,
                offset=offset,
            )
            if not results["metadatas"]:
                break
            all_metadatas.extend(results["metadatas"])
            offset += batch_size

        return all_metadatas

    def get_all_file_paths(self) -> set[str]:
        """Return all unique file paths stored in the index."""
        paths: set[str] = set()
        for meta in self._paginated_get_metadatas():
            fp = meta.get("file_path", "")
            if fp:
                paths.add(str(fp))
        return paths

    def get_all_modules(self) -> set[str]:
        """Return all unique module names stored in the index."""
        modules: set[str] = set()
        for meta in self._paginated_get_metadatas():
            mod = meta.get("module", "")
            if mod:
                modules.add(str(mod))
        return modules

    def drop_collection(self) -> None:
        """Drop and recreate the collection (for reindex)."""
        self._client.delete_collection(self._collection_name)
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        logger.info("Collection '%s' dropped and recreated", self._collection_name)

    def _results_to_chunks(self, results: dict) -> list[Chunk]:
        """Convert ChromaDB query results to Chunk objects."""
        chunks: list[Chunk] = []
        if not results["ids"] or not results["ids"][0]:
            return chunks

        ids = results["ids"][0]
        documents = results["documents"][0] if results.get("documents") else [""] * len(ids)
        metadatas = results["metadatas"][0] if results.get("metadatas") else [{}] * len(ids)

        for doc_id, doc, meta in zip(ids, documents, metadatas):
            chunks.append(Chunk.from_chroma(doc_id, doc or "", meta or {}))
        return chunks

    def _get_results_to_chunks(self, results: dict) -> list[Chunk]:
        """Convert ChromaDB get results (flat, not nested) to Chunk objects."""
        chunks: list[Chunk] = []
        if not results["ids"]:
            return chunks

        ids = results["ids"]
        documents = results.get("documents") or [""] * len(ids)
        metadatas = results.get("metadatas") or [{}] * len(ids)

        for doc_id, doc, meta in zip(ids, documents, metadatas):
            chunks.append(Chunk.from_chroma(doc_id, doc or "", meta or {}))
        return chunks
