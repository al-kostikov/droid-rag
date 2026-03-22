"""Unit tests for FileParser (C-2.1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from droid_rag.config import Config
from droid_rag.indexer.parser import FileParser


@pytest.fixture
def parser(fixtures_dir: Path) -> FileParser:
    cfg = Config(project_path=str(fixtures_dir))
    return FileParser(cfg, fixtures_dir)


@pytest.mark.unit
class TestFileDiscovery:
    def test_discovers_supported_files(self, parser: FileParser, fixtures_dir: Path) -> None:
        files = parser.discover_files()
        extensions = {f.suffix for f in files}
        assert ".kt" in extensions
        assert ".java" in extensions
        assert ".xml" in extensions
        assert ".md" in extensions

    def test_discovers_gradle_kts(self, parser: FileParser) -> None:
        files = parser.discover_files()
        names = {f.name for f in files}
        assert "build.gradle.kts" in names

    def test_skips_git_directory(self, parser: FileParser) -> None:
        files = parser.discover_files()
        for f in files:
            assert ".git" not in f.parts

    def test_skip_patterns(self, tmp_path: Path) -> None:
        # Create a project with a build/ directory
        (tmp_path / "build" / "output").mkdir(parents=True)
        (tmp_path / "build" / "output" / "app.kt").write_text("class App {}")
        (tmp_path / "src").mkdir(exist_ok=True)
        (tmp_path / "src" / "main.kt").write_text("class Main {}")

        cfg = Config(project_path=str(tmp_path))
        p = FileParser(cfg, tmp_path)
        files = p.discover_files()
        file_strs = [str(f) for f in files]
        assert not any("build/" in s for s in file_strs)
        assert any("main.kt" in s for s in file_strs)


@pytest.mark.unit
class TestKotlinParsing:
    def test_extracts_package(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        assert meta is not None
        assert meta.package_name == "com.example.app"

    def test_extracts_classes(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        assert "UserRepository" in meta.class_names

    def test_extracts_interfaces(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        assert "UserDao" in meta.interface_names

    def test_extracts_functions(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        assert "getUser" in meta.function_names
        assert "getAllUsers" in meta.function_names

    def test_extracts_imports(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        assert "android.util.Log" in meta.imports

    def test_language_is_kotlin(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        assert meta.language == "kotlin"
        assert meta.file_type == ".kt"


@pytest.mark.unit
class TestJavaParsing:
    def test_extracts_java_class(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/java/com/example/app/NetworkUtils.java")
        assert meta is not None
        assert "NetworkUtils" in meta.class_names

    def test_extracts_java_methods(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/java/com/example/app/NetworkUtils.java")
        assert "isNetworkAvailable" in meta.function_names
        assert "isWifiConnected" in meta.function_names

    def test_java_language(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/java/com/example/app/NetworkUtils.java")
        assert meta.language == "java"
        assert meta.file_type == ".java"


@pytest.mark.unit
class TestModuleDetection:
    def test_detects_app_module(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        assert meta.module == "app"

    def test_root_module_for_top_level_files(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "README.md")
        assert meta.module == "root"


@pytest.mark.unit
class TestEdgeCases:
    def test_skips_binary_file(self, tmp_path: Path) -> None:
        """Binary files should be skipped (AC-1.1.2)."""
        binary_file = tmp_path / "data.kt"
        binary_file.write_bytes(b"class Foo {\x00\x01\x02}")

        cfg = Config(project_path=str(tmp_path))
        p = FileParser(cfg, tmp_path)
        result = p.parse_file(binary_file)
        assert result is None

    def test_skips_invalid_encoding(self, tmp_path: Path) -> None:
        """Files with invalid encoding should be skipped (AC-1.1.3)."""
        bad_file = tmp_path / "bad.kt"
        bad_file.write_bytes(b"\x80\x81\x82\x83")

        cfg = Config(project_path=str(tmp_path))
        p = FileParser(cfg, tmp_path)
        result = p.parse_file(bad_file)
        assert result is None

    def test_file_type_detection_gradle_kts(self, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/build.gradle.kts")
        assert meta.file_type == ".gradle.kts"
        assert meta.language == "gradle"

    def test_is_supported_handles_compound_extension(self, parser: FileParser, tmp_path: Path) -> None:
        assert parser.is_supported(Path("settings.gradle.kts"))
        assert parser.is_supported(Path("build.gradle"))
        assert not parser.is_supported(Path("image.png"))
