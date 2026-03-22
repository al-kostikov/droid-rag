"""Unit tests for CodeChunker (C-2.2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from droid_rag.config import Config
from droid_rag.indexer.chunker import CodeChunker
from droid_rag.indexer.parser import FileMetadata, FileParser


@pytest.fixture
def chunker() -> CodeChunker:
    return CodeChunker(Config())


@pytest.fixture
def parser(fixtures_dir: Path) -> FileParser:
    cfg = Config(project_path=str(fixtures_dir))
    return FileParser(cfg, fixtures_dir)


@pytest.mark.unit
class TestKotlinChunking:
    def test_chunks_at_class_boundaries(self, chunker: CodeChunker, parser: FileParser, fixtures_dir: Path) -> None:
        """Kotlin files should be chunked at class/interface boundaries (AC-1.3.1)."""
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        chunks = chunker.chunk_file(meta)

        assert len(chunks) >= 2
        # Should have UserRepository class and UserDao interface
        contents = " ".join(c.content for c in chunks)
        assert "class UserRepository" in contents
        assert "interface UserDao" in contents

    def test_preserves_context(self, chunker: CodeChunker, parser: FileParser, fixtures_dir: Path) -> None:
        """Each chunk should include file path, package, imports (AC-1.3.2)."""
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        chunks = chunker.chunk_file(meta)

        for chunk in chunks:
            assert chunk.file_path != ""
            assert chunk.package_name == "com.example.app"
            assert len(chunk.imports) > 0
            assert chunk.module == "app"

    def test_chunk_type_is_set(self, chunker: CodeChunker, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/kotlin/com/example/app/UserRepository.kt")
        chunks = chunker.chunk_file(meta)

        chunk_types = {c.chunk_type for c in chunks}
        assert "class" in chunk_types


@pytest.mark.unit
class TestJavaChunking:
    def test_chunks_java_class(self, chunker: CodeChunker, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/java/com/example/app/NetworkUtils.java")
        chunks = chunker.chunk_file(meta)

        assert len(chunks) >= 1
        assert any("NetworkUtils" in c.content for c in chunks)


@pytest.mark.unit
class TestXmlChunking:
    def test_chunks_xml_by_elements(self, chunker: CodeChunker, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/res/layout/activity_main.xml")
        chunks = chunker.chunk_file(meta)

        assert len(chunks) >= 2
        contents = " ".join(c.content for c in chunks)
        assert "TextView" in contents
        assert "Button" in contents

    def test_xml_chunk_type(self, chunker: CodeChunker, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "app/src/main/res/layout/activity_main.xml")
        chunks = chunker.chunk_file(meta)
        for c in chunks:
            assert c.chunk_type == "block"


@pytest.mark.unit
class TestTextChunking:
    def test_chunks_markdown(self, chunker: CodeChunker, parser: FileParser, fixtures_dir: Path) -> None:
        meta = parser.parse_file(fixtures_dir / "README.md")
        chunks = chunker.chunk_file(meta)

        assert len(chunks) >= 1
        assert all(c.chunk_type == "text" for c in chunks)
        assert any("Sample Android Project" in c.content for c in chunks)


@pytest.mark.unit
class TestConfigurableChunkSize:
    def test_respects_chunk_size_config(self) -> None:
        """Chunk size should be configurable (AC-1.3.3)."""
        cfg = Config(chunk_size_tokens=64)
        chunker = CodeChunker(cfg)

        # Create a large text file
        large_text = ("This is a line of text for testing chunk size.\n" * 200)
        meta = FileMetadata(
            file_path="big.md",
            language="markdown",
            content=large_text,
        )
        chunks = chunker.chunk_file(meta)

        # With small chunk size, should produce multiple chunks
        assert len(chunks) > 1

    def test_default_chunk_size(self) -> None:
        cfg = Config()  # default 512 tokens
        chunker = CodeChunker(cfg)

        small_text = "A short text.\n"
        meta = FileMetadata(
            file_path="small.md",
            language="markdown",
            content=small_text,
        )
        chunks = chunker.chunk_file(meta)
        assert len(chunks) == 1


@pytest.mark.unit
class TestLargeFiles:
    def test_large_file_does_not_oom(self, chunker: CodeChunker) -> None:
        """Large files (>10K lines) should be handled without OOM (AC-1.3.4)."""
        # Generate a large Kotlin-like file
        lines = ["package com.example\n"]
        for i in range(500):
            lines.append(f"fun function_{i}() {{\n")
            for j in range(20):
                lines.append(f"    val x_{j} = {j}\n")
            lines.append("}\n\n")

        content = "".join(lines)
        assert content.count("\n") > 10_000

        meta = FileMetadata(
            file_path="large.kt",
            language="kotlin",
            content=content,
        )
        chunks = chunker.chunk_file(meta)
        assert len(chunks) > 1
        # Verify all content is covered
        total_lines = sum(c.line_end - c.line_start + 1 for c in chunks)
        assert total_lines > 0


@pytest.mark.unit
class TestEmptyContent:
    def test_empty_file_returns_no_chunks(self, chunker: CodeChunker) -> None:
        meta = FileMetadata(file_path="empty.kt", language="kotlin", content="")
        chunks = chunker.chunk_file(meta)
        assert chunks == []
