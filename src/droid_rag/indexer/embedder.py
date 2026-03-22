"""Embedding generation using sentence-transformers (C-2.3)."""

from __future__ import annotations

import logging

import torch
from sentence_transformers import SentenceTransformer

from droid_rag.config import Config

logger = logging.getLogger(__name__)


class Embedder:
    """Wraps sentence-transformers model for embedding generation.

    Auto-detects MPS on Apple Silicon, falls back to CPU (C-2.3).
    Catches OutOfMemoryError with user-friendly message (AC-3.3).
    """

    def __init__(self, config: Config) -> None:
        self._model_name = config.embedding_model
        self._batch_size = config.embedding_batch_size
        self._device = self._resolve_device(config.device)
        self._model: SentenceTransformer | None = None

    @staticmethod
    def _resolve_device(device_config: str) -> str:
        """Resolve device string to actual device (C-2.3, AC-3.1, AC-3.2)."""
        if device_config == "auto":
            if torch.backends.mps.is_available():
                logger.info("MPS device detected, using Apple Silicon acceleration")
                return "mps"
            logger.info("MPS not available, falling back to CPU")
            return "cpu"
        return device_config

    def _load_model(self) -> SentenceTransformer:
        """Lazy-load the embedding model."""
        if self._model is None:
            logger.info("Loading embedding model '%s' on device '%s'", self._model_name, self._device)
            try:
                self._model = SentenceTransformer(self._model_name, device=self._device)
            except RuntimeError as e:
                if "out of memory" in str(e).lower() or "OutOfMemoryError" in str(e):
                    logger.error(
                        "Out of memory loading model '%s'. "
                        "Try a lighter model (e.g., 'all-MiniLM-L6-v2') "
                        "or reduce embedding_batch_size in config.",
                        self._model_name,
                    )
                    raise SystemExit(1) from e
                raise
        return self._model

    @property
    def dimension(self) -> int:
        """Return the embedding dimension of the loaded model."""
        model = self._load_model()
        return model.get_sentence_embedding_dimension()

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Generate embeddings for a list of texts.

        Args:
            texts: List of text strings to embed.

        Returns:
            List of embedding vectors (each a list of floats).
        """
        if not texts:
            return []

        model = self._load_model()

        try:
            embeddings = model.encode(
                texts,
                batch_size=self._batch_size,
                show_progress_bar=False,
                convert_to_numpy=True,
            )
            return embeddings.tolist()
        except RuntimeError as e:
            if "out of memory" in str(e).lower():
                logger.error(
                    "Out of memory during embedding. "
                    "Try reducing embedding_batch_size (current: %d) "
                    "or using a lighter model in config.",
                    self._batch_size,
                )
                raise SystemExit(1) from e
            raise

    def embed_single(self, text: str) -> list[float]:
        """Generate embedding for a single text string."""
        results = self.embed([text])
        return results[0]
