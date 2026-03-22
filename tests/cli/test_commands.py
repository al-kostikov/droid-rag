"""Unit tests for CLI commands (C-2.6)."""

from __future__ import annotations

import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from droid_rag.cli.commands import cli


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def fixture_config(tmp_path: Path, fixtures_dir: Path) -> Path:
    """Create a config file pointing to a copy of fixtures."""
    project = tmp_path / "project"
    shutil.copytree(fixtures_dir, project)

    config_file = tmp_path / "test_config.yaml"
    config_file.write_text(f"""
project_path: "{project}"
branch: "develop"
supported_extensions:
  - ".kt"
  - ".java"
  - ".xml"
  - ".gradle.kts"
  - ".md"
skip_patterns:
  - "build/"
  - ".gradle/"
chunk_size_tokens: 512
embedding_model: "all-MiniLM-L6-v2"
embedding_batch_size: 32
device: "cpu"
chroma_db_path: ".rag/chroma_db"
collection_name: "test_codebase"
log_level: "WARNING"
lock_file_path: ".rag/indexing.lock"
""")
    return config_file


@pytest.mark.unit
class TestCLIHelp:
    def test_main_help(self, runner: CliRunner) -> None:
        result = runner.invoke(cli, ["--help"])
        assert result.exit_code == 0
        assert "Droid RAG" in result.output

    def test_index_help(self, runner: CliRunner) -> None:
        result = runner.invoke(cli, ["index", "--help"])
        assert result.exit_code == 0
        assert "Full indexation" in result.output

    def test_reindex_help(self, runner: CliRunner) -> None:
        result = runner.invoke(cli, ["reindex", "--help"])
        assert result.exit_code == 0

    def test_update_help(self, runner: CliRunner) -> None:
        result = runner.invoke(cli, ["update", "--help"])
        assert result.exit_code == 0

    def test_status_help(self, runner: CliRunner) -> None:
        result = runner.invoke(cli, ["status", "--help"])
        assert result.exit_code == 0

    def test_setup_help(self, runner: CliRunner) -> None:
        result = runner.invoke(cli, ["setup", "--help"])
        assert result.exit_code == 0

    def test_serve_help(self, runner: CliRunner) -> None:
        result = runner.invoke(cli, ["serve", "--help"])
        assert result.exit_code == 0

    def test_all_six_commands_present(self, runner: CliRunner) -> None:
        result = runner.invoke(cli, ["--help"])
        for cmd in ["index", "reindex", "update", "status", "setup", "serve"]:
            assert cmd in result.output, f"Command '{cmd}' not found in help output"


@pytest.mark.unit
class TestIndexCommand:
    @patch("droid_rag.cli.commands._build_components")
    def test_index_runs(self, mock_build: MagicMock, runner: CliRunner, fixture_config: Path) -> None:
        mock_updater = MagicMock()
        mock_updater.full_index.return_value = 42
        mock_store = MagicMock()
        mock_build.return_value = (mock_updater, mock_store)

        result = runner.invoke(cli, ["index", "--config", str(fixture_config)])
        assert result.exit_code == 0
        assert "42 chunks" in result.output
        mock_updater.full_index.assert_called_once()


@pytest.mark.unit
class TestReindexCommand:
    @patch("droid_rag.cli.commands._build_components")
    def test_reindex_runs(self, mock_build: MagicMock, runner: CliRunner, fixture_config: Path) -> None:
        mock_updater = MagicMock()
        mock_updater.reindex.return_value = 30
        mock_store = MagicMock()
        mock_build.return_value = (mock_updater, mock_store)

        result = runner.invoke(cli, ["reindex", "--config", str(fixture_config)])
        assert result.exit_code == 0
        assert "30 chunks" in result.output
        mock_updater.reindex.assert_called_once()


@pytest.mark.unit
class TestUpdateCommand:
    @patch("droid_rag.cli.commands._build_components")
    def test_update_runs(self, mock_build: MagicMock, runner: CliRunner, fixture_config: Path) -> None:
        mock_updater = MagicMock()
        mock_updater.incremental_update.return_value = 5
        mock_store = MagicMock()
        mock_build.return_value = (mock_updater, mock_store)

        result = runner.invoke(cli, ["update", "--config", str(fixture_config)])
        assert result.exit_code == 0
        assert "5 chunks" in result.output


@pytest.mark.unit
class TestStatusCommand:
    def test_status_no_index(self, runner: CliRunner, fixture_config: Path) -> None:
        result = runner.invoke(cli, ["status", "--config", str(fixture_config)])
        assert result.exit_code == 0
        assert "No index found" in result.output

    def test_status_with_index(self, runner: CliRunner, fixture_config: Path) -> None:
        import yaml
        cfg = yaml.safe_load(fixture_config.read_text())
        db_path = Path(cfg["project_path"]) / cfg["chroma_db_path"]
        db_path.mkdir(parents=True)

        mock_store = MagicMock()
        mock_store.count = 100
        mock_store.get_all_file_paths.return_value = {"a.kt", "b.kt"}
        mock_store.get_all_modules.return_value = {"app", "core"}

        with patch("droid_rag.storage.chroma_store.ChromaStore", return_value=mock_store):
            result = runner.invoke(cli, ["status", "--config", str(fixture_config)])
        assert result.exit_code == 0
        assert "100" in result.output


@pytest.mark.unit
class TestSetupCommand:
    def test_setup_creates_rag_dir(self, runner: CliRunner, fixture_config: Path) -> None:
        import yaml
        cfg = yaml.safe_load(fixture_config.read_text())
        project_path = Path(cfg["project_path"])

        result = runner.invoke(cli, ["setup", "--config", str(fixture_config)])
        assert result.exit_code == 0
        assert (project_path / ".rag").exists()
        assert "Setup complete" in result.output

    def test_setup_validates_deps(self, runner: CliRunner, fixture_config: Path) -> None:
        result = runner.invoke(cli, ["setup", "--config", str(fixture_config)])
        assert "dependencies" in result.output.lower()
