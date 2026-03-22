"""Configuration loader for Droid RAG."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "default.yaml"


@dataclass
class Config:
    """RAG system configuration."""

    # Target project
    project_path: str = "/path/to/android/project"
    branch: str = "develop"

    # Indexing
    supported_extensions: list[str] = field(default_factory=lambda: [
        ".kt", ".java", ".xml", ".gradle", ".gradle.kts",
        ".properties", ".pro", ".yml", ".yaml", ".md", ".txt", ".rst",
    ])
    skip_patterns: list[str] = field(default_factory=lambda: [
        "build/", ".gradle/", ".idea/", "*.apk", "*.so", "*.png", "*.jpg",
    ])
    chunk_size_tokens: int = 512

    # Embeddings
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_batch_size: int = 32
    device: str = "auto"

    # Storage
    chroma_db_path: str = ".rag/chroma_db"
    collection_name: str = "android_codebase"

    # Logging
    log_level: str = "INFO"

    # Lock
    lock_file_path: str = ".rag/indexing.lock"


def load_config(config_path: Path | None = None) -> Config:
    """Load configuration from a YAML file.

    Args:
        config_path: Path to the YAML config file.
                     Defaults to config/default.yaml in the project root.

    Returns:
        A Config dataclass with all settings.
    """
    # Check DROID_RAG_CONFIG env var if no explicit path given
    if config_path is None:
        env_path = os.environ.get("DROID_RAG_CONFIG")
        if env_path:
            config_path = Path(env_path)

    path = config_path or _DEFAULT_CONFIG_PATH

    if not path.exists():
        logger.warning("Config file not found at %s, using defaults", path)
        return Config()

    with path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    if not isinstance(raw, dict):
        logger.warning("Config file %s is empty or invalid, using defaults", path)
        return Config()

    return Config(**{k: v for k, v in raw.items() if k in Config.__dataclass_fields__})
