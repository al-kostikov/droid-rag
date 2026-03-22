"""Unit tests for Embedder (C-2.3)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from droid_rag.config import Config
from droid_rag.indexer.embedder import Embedder


@pytest.mark.unit
class TestDeviceSelection:
    @patch("droid_rag.indexer.embedder.torch")
    def test_selects_mps_when_available(self, mock_torch: MagicMock) -> None:
        """Should use MPS on Apple Silicon (AC-3.1)."""
        mock_torch.backends.mps.is_available.return_value = True
        cfg = Config(device="auto")
        embedder = Embedder(cfg)
        assert embedder._device == "mps"

    @patch("droid_rag.indexer.embedder.torch")
    def test_falls_back_to_cpu(self, mock_torch: MagicMock) -> None:
        """Should fall back to CPU when MPS unavailable (AC-3.2)."""
        mock_torch.backends.mps.is_available.return_value = False
        cfg = Config(device="auto")
        embedder = Embedder(cfg)
        assert embedder._device == "cpu"

    def test_explicit_device(self) -> None:
        cfg = Config(device="cpu")
        embedder = Embedder(cfg)
        assert embedder._device == "cpu"


@pytest.mark.unit
class TestEmbedding:
    @patch("droid_rag.indexer.embedder.SentenceTransformer")
    def test_embed_returns_vectors(self, mock_st_class: MagicMock) -> None:
        mock_model = MagicMock()
        mock_model.encode.return_value = np.array([[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]])
        mock_st_class.return_value = mock_model

        cfg = Config(device="cpu")
        embedder = Embedder(cfg)
        result = embedder.embed(["hello", "world"])

        assert len(result) == 2
        assert len(result[0]) == 3
        mock_model.encode.assert_called_once()

    @patch("droid_rag.indexer.embedder.SentenceTransformer")
    def test_embed_empty_list(self, mock_st_class: MagicMock) -> None:
        cfg = Config(device="cpu")
        embedder = Embedder(cfg)
        result = embedder.embed([])
        assert result == []
        mock_st_class.assert_not_called()

    @patch("droid_rag.indexer.embedder.SentenceTransformer")
    def test_embed_single(self, mock_st_class: MagicMock) -> None:
        mock_model = MagicMock()
        mock_model.encode.return_value = np.array([[0.1, 0.2, 0.3]])
        mock_st_class.return_value = mock_model

        cfg = Config(device="cpu")
        embedder = Embedder(cfg)
        result = embedder.embed_single("hello")

        assert len(result) == 3

    @patch("droid_rag.indexer.embedder.SentenceTransformer")
    def test_batch_size_from_config(self, mock_st_class: MagicMock) -> None:
        mock_model = MagicMock()
        mock_model.encode.return_value = np.array([[0.1]])
        mock_st_class.return_value = mock_model

        cfg = Config(device="cpu", embedding_batch_size=16)
        embedder = Embedder(cfg)
        embedder.embed(["test"])

        _, kwargs = mock_model.encode.call_args
        assert kwargs["batch_size"] == 16


@pytest.mark.unit
class TestOOMHandling:
    @patch("droid_rag.indexer.embedder.SentenceTransformer")
    def test_oom_on_model_load(self, mock_st_class: MagicMock) -> None:
        """Should exit with message on OOM during model load (AC-3.3)."""
        mock_st_class.side_effect = RuntimeError("CUDA out of memory")

        cfg = Config(device="cpu")
        embedder = Embedder(cfg)

        with pytest.raises(SystemExit):
            embedder.embed(["test"])

    @patch("droid_rag.indexer.embedder.SentenceTransformer")
    def test_oom_on_encode(self, mock_st_class: MagicMock) -> None:
        """Should exit with message on OOM during encoding (AC-3.3)."""
        mock_model = MagicMock()
        mock_model.encode.side_effect = RuntimeError("out of memory")
        mock_st_class.return_value = mock_model

        cfg = Config(device="cpu")
        embedder = Embedder(cfg)

        with pytest.raises(SystemExit):
            embedder.embed(["test"])
