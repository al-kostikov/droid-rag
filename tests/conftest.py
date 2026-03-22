"""Shared pytest fixtures for Droid RAG tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from droid_rag.config import Config, load_config

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    """Path to the test fixtures directory."""
    return FIXTURES_DIR


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """Provide a Config instance with tmp_path-based storage paths."""
    cfg = load_config()
    cfg.project_path = str(FIXTURES_DIR)
    cfg.chroma_db_path = str(tmp_path / "chroma_db")
    cfg.lock_file_path = str(tmp_path / "indexing.lock")
    return cfg


@pytest.fixture
def sample_project(tmp_path: Path) -> Path:
    """Copy the fixture project to a temporary directory for isolated tests."""
    dest = tmp_path / "project"
    shutil.copytree(FIXTURES_DIR, dest)
    return dest
