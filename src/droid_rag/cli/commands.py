"""CLI commands for Droid RAG (C-2.6)."""

from __future__ import annotations

import logging
import shutil
import sys
import time
from pathlib import Path

import click

from droid_rag.config import Config, load_config
from droid_rag.logging_setup import setup_logging

logger = logging.getLogger(__name__)


def _build_components(config: Config) -> tuple:
    """Lazy-import and construct all indexer components."""
    from droid_rag.indexer.chunker import CodeChunker
    from droid_rag.indexer.embedder import Embedder
    from droid_rag.indexer.parser import FileParser
    from droid_rag.indexer.updater import Updater
    from droid_rag.storage.chroma_store import ChromaStore

    project_path = Path(config.project_path)
    parser = FileParser(config, project_path)
    chunker = CodeChunker(config)
    embedder = Embedder(config)
    store = ChromaStore(config, project_path)
    updater = Updater(config, parser, chunker, embedder, store)
    return updater, store


_config_option = click.option(
    "--config", "config_path",
    type=click.Path(exists=True),
    default=None,
    help="Path to config YAML file",
)


def _get_config(config_path: str | None) -> Config:
    """Load config and setup logging."""
    cfg = load_config(Path(config_path) if config_path else None)
    setup_logging(cfg.log_level)
    return cfg


@click.group()
def cli() -> None:
    """Droid RAG — RAG system for Android projects."""


@cli.command()
@_config_option
def index(config_path: str | None) -> None:
    """Full indexation of the codebase."""
    config = _get_config(config_path)
    from droid_rag.locking import IndexLock

    try:
        with IndexLock(config) as lock:
            if lock is None:
                click.echo("Another indexing process is running. Skipping.")
                return

            click.echo(f"Starting full index of {config.project_path}")
            start = time.monotonic()
            updater, store = _build_components(config)
            count = updater.full_index()
            elapsed = time.monotonic() - start
            click.echo(f"Indexed {count} chunks in {elapsed:.1f}s")
    except KeyboardInterrupt:
        click.echo("\nIndexing interrupted. Partial results discarded.")


@cli.command()
@_config_option
def reindex(config_path: str | None) -> None:
    """Drop and rebuild the entire index."""
    config = _get_config(config_path)
    from droid_rag.locking import IndexLock

    try:
        with IndexLock(config) as lock:
            if lock is None:
                click.echo("Another indexing process is running. Skipping.")
                return

            click.echo(f"Dropping and rebuilding index for {config.project_path}")
            start = time.monotonic()
            updater, store = _build_components(config)
            count = updater.reindex()
            elapsed = time.monotonic() - start
            click.echo(f"Reindexed {count} chunks in {elapsed:.1f}s")
    except KeyboardInterrupt:
        click.echo("\nReindexing interrupted.")


@cli.command()
@_config_option
def update(config_path: str | None) -> None:
    """Manual incremental update (same logic as post-merge hook)."""
    config = _get_config(config_path)
    from droid_rag.locking import IndexLock

    try:
        with IndexLock(config) as lock:
            if lock is None:
                click.echo("Another indexing process is running. Skipping.")
                return

            click.echo("Running incremental update...")
            start = time.monotonic()
            updater, store = _build_components(config)
            count = updater.incremental_update()
            elapsed = time.monotonic() - start
            click.echo(f"Updated {count} chunks in {elapsed:.1f}s")
    except KeyboardInterrupt:
        click.echo("\nUpdate interrupted.")


@cli.command()
@_config_option
def status(config_path: str | None) -> None:
    """Display index statistics."""
    config = _get_config(config_path)
    from droid_rag.storage.chroma_store import ChromaStore

    project_path = Path(config.project_path)
    db_path = project_path / config.chroma_db_path

    if not db_path.exists():
        click.echo("No index found. Run 'rag index' first.")
        return

    try:
        store = ChromaStore(config, project_path)
        chunk_count = store.count
        file_paths = store.get_all_file_paths()
        modules = store.get_all_modules()

        # Read last indexed commit
        commit_file = project_path / ".rag" / "last_indexed_commit"
        last_commit = commit_file.read_text().strip() if commit_file.exists() else "unknown"

        click.echo(f"Index path:    {db_path}")
        click.echo(f"Collection:    {config.collection_name}")
        click.echo(f"Total chunks:  {chunk_count}")
        click.echo(f"Indexed files: {len(file_paths)}")
        click.echo(f"Modules:       {', '.join(sorted(modules)) if modules else 'none'}")
        click.echo(f"Last commit:   {last_commit}")
    except Exception as e:
        click.echo(f"Error reading index: {e}")


@cli.command()
@_config_option
def setup(config_path: str | None) -> None:
    """Initial project setup: create .rag/ directory, install git hook, validate deps."""
    config = _get_config(config_path)
    project_path = Path(config.project_path)

    # Create .rag/ directory
    rag_dir = project_path / ".rag"
    rag_dir.mkdir(parents=True, exist_ok=True)
    click.echo(f"Created {rag_dir}")

    # Install git hook
    hooks_source = Path(__file__).resolve().parent.parent.parent.parent / "hooks" / "post-merge"
    git_hooks_dir = project_path / ".git" / "hooks"

    if git_hooks_dir.exists() and hooks_source.exists():
        dest = git_hooks_dir / "post-merge"
        # Read hook template and inject the real path to the rag executable
        hook_text = hooks_source.read_text()
        rag_bin = shutil.which("rag") or (Path(sys.executable).parent / "rag")
        hook_text = hook_text.replace("__RAG_BIN__", str(rag_bin))
        dest.write_text(hook_text)
        dest.chmod(0o755)
        click.echo(f"Installed post-merge hook to {dest} (rag: {rag_bin})")
    elif not git_hooks_dir.exists():
        click.echo(f"Warning: {git_hooks_dir} not found. Is this a git repository?")
    elif not hooks_source.exists():
        click.echo(f"Warning: Hook source not found at {hooks_source}")

    # Validate dependencies
    click.echo("Validating dependencies...")
    errors = []
    for pkg in ["chromadb", "sentence_transformers", "mcp", "tree_sitter_languages", "git", "yaml", "click", "torch", "filelock"]:
        try:
            __import__(pkg)
        except ImportError:
            errors.append(pkg)

    if errors:
        click.echo(f"Missing packages: {', '.join(errors)}")
        click.echo("Run: pip install -e .")
    else:
        click.echo("All dependencies available.")

    click.echo("Setup complete.")


@cli.command()
@_config_option
def serve(config_path: str | None) -> None:
    """Start the MCP server (stdio transport) for Claude Code integration."""
    _get_config(config_path)  # validate config and setup logging
    import asyncio
    from droid_rag.mcp_server.server import run_server

    click.echo("Starting MCP server via stdio...", err=True)
    try:
        asyncio.run(run_server())
    except KeyboardInterrupt:
        click.echo("\nMCP server stopped.", err=True)
