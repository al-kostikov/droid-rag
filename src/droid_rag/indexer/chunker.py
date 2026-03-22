"""Code-aware chunker using tree-sitter for AST-based splitting (C-2.2)."""

from __future__ import annotations

import logging
import warnings
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from droid_rag.config import Config
from droid_rag.indexer.parser import FileMetadata
from droid_rag.models import Chunk

logger = logging.getLogger(__name__)

# Suppress tree-sitter-languages FutureWarning about deprecated API
warnings.filterwarnings("ignore", category=FutureWarning, module="tree_sitter")

# Approximate tokens-to-chars ratio (1 token ≈ 4 chars for code)
_CHARS_PER_TOKEN = 4

# Tree-sitter node types that represent logical code units
_KOTLIN_CHUNK_TYPES = {
    "class_declaration",
    "object_declaration",
    "function_declaration",
}
_JAVA_CHUNK_TYPES = {
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "method_declaration",
    "constructor_declaration",
}

# Large file threshold (lines)
_LARGE_FILE_THRESHOLD = 10_000


@dataclass
class _RawChunk:
    """Intermediate chunk before creating the final Chunk model."""

    content: str
    line_start: int
    line_end: int
    chunk_type: str


class CodeChunker:
    """Splits source files into semantically meaningful chunks (C-2.2).

    - Uses tree-sitter for AST-based chunking of .kt and .java files
    - Uses XML-aware chunking for .xml files
    - Falls back to text-based chunking for other files
    - Preserves context (file path, package, imports) in every chunk
    """

    def __init__(self, config: Config) -> None:
        self._max_chunk_chars = config.chunk_size_tokens * _CHARS_PER_TOKEN
        self._parsers: dict[str, object] = {}

    def _get_parser(self, language: str) -> object | None:
        """Lazy-load tree-sitter parser for a language."""
        if language not in self._parsers:
            try:
                import tree_sitter_languages
                self._parsers[language] = tree_sitter_languages.get_parser(language)
            except Exception:
                logger.debug("No tree-sitter parser available for %s", language)
                self._parsers[language] = None
        return self._parsers[language]

    def chunk_file(self, metadata: FileMetadata) -> list[Chunk]:
        """Split a parsed file into chunks, preserving context."""
        if not metadata.content:
            return []

        if metadata.language in ("kotlin", "java"):
            raw_chunks = self._chunk_with_tree_sitter(metadata)
        elif metadata.language == "xml":
            raw_chunks = self._chunk_xml(metadata)
        else:
            raw_chunks = self._chunk_text(metadata.content)

        if not raw_chunks:
            # Fallback: single chunk for the whole file
            raw_chunks = [_RawChunk(
                content=metadata.content,
                line_start=1,
                line_end=metadata.content.count("\n") + 1,
                chunk_type="text",
            )]

        # Ensure unique IDs when multiple chunks share the same line_start
        seen_ids: dict[str, int] = {}
        result_chunks: list[Chunk] = []
        for rc in raw_chunks:
            base_id = f"{metadata.file_path}:{rc.line_start}"
            if base_id in seen_ids:
                seen_ids[base_id] += 1
                chunk_id = f"{base_id}:{seen_ids[base_id]}"
            else:
                seen_ids[base_id] = 0
                chunk_id = base_id
            result_chunks.append(Chunk(
                id=chunk_id,
                content=rc.content,
                file_path=metadata.file_path,
                line_start=rc.line_start,
                line_end=rc.line_end,
                module=metadata.module,
                language=metadata.language,
                chunk_type=rc.chunk_type,
                file_type=metadata.file_type,
                package_name=metadata.package_name,
                imports=metadata.imports,
                class_names=metadata.class_names,
                function_names=metadata.function_names,
                interface_names=metadata.interface_names,
            ))

        return result_chunks

    def _chunk_with_tree_sitter(self, metadata: FileMetadata) -> list[_RawChunk]:
        """AST-based chunking for Kotlin and Java files."""
        lang_name = "kotlin" if metadata.language == "kotlin" else "java"
        parser = self._get_parser(lang_name)
        if parser is None:
            return self._chunk_text(metadata.content)

        content_bytes = metadata.content.encode("utf-8")
        tree = parser.parse(content_bytes)
        root = tree.root_node

        chunk_types = _KOTLIN_CHUNK_TYPES if lang_name == "kotlin" else _JAVA_CHUNK_TYPES
        chunks: list[_RawChunk] = []

        # Collect top-level declarations and class-body members
        self._collect_ast_chunks(root, content_bytes, chunk_types, chunks)

        if not chunks:
            return self._chunk_text(metadata.content)

        # Split oversized chunks further by text
        result: list[_RawChunk] = []
        for chunk in chunks:
            if len(chunk.content) > self._max_chunk_chars:
                result.extend(self._split_large_chunk(chunk))
            else:
                result.append(chunk)

        return result

    def _collect_ast_chunks(
        self,
        node: object,
        content_bytes: bytes,
        chunk_types: set[str],
        chunks: list[_RawChunk],
    ) -> None:
        """Recursively collect AST nodes that form logical chunks."""
        for child in node.children:
            if child.type in chunk_types:
                text = content_bytes[child.start_byte:child.end_byte].decode("utf-8", errors="replace")
                chunk_type = self._node_type_to_chunk_type(child.type)
                chunks.append(_RawChunk(
                    content=text,
                    line_start=child.start_point[0] + 1,
                    line_end=child.end_point[0] + 1,
                    chunk_type=chunk_type,
                ))
            elif child.type in ("class_body", "program", "source_file"):
                # Recurse into class bodies to find nested declarations
                self._collect_ast_chunks(child, content_bytes, chunk_types, chunks)

    def _node_type_to_chunk_type(self, node_type: str) -> str:
        """Map tree-sitter node type to Chunk chunk_type."""
        if "interface" in node_type:
            return "interface"
        if "class" in node_type or "object" in node_type or "enum" in node_type:
            return "class"
        if "function" in node_type or "method" in node_type or "constructor" in node_type:
            return "function"
        return "block"

    def _chunk_xml(self, metadata: FileMetadata) -> list[_RawChunk]:
        """XML-aware chunking: split by top-level elements."""
        try:
            root = ET.fromstring(metadata.content)
        except ET.ParseError:
            logger.warning("Failed to parse XML %s, falling back to text chunking", metadata.file_path)
            return self._chunk_text(metadata.content)

        lines = metadata.content.split("\n")
        chunks: list[_RawChunk] = []

        if not list(root):
            # No children — single chunk
            return self._chunk_text(metadata.content)

        for child in root:
            # ET doesn't track line numbers well, so search for the element tag in lines
            tag = child.tag
            if "}" in tag:
                # Strip namespace
                tag = tag.split("}")[-1]

            element_text = _element_to_string(child)
            if not element_text.strip():
                continue

            # Find line number by searching for the element start
            line_start = 1
            for i, line in enumerate(lines):
                if f"<{tag}" in line or f"<{child.tag}" in line:
                    line_start = i + 1
                    break

            line_count = element_text.count("\n") + 1
            chunks.append(_RawChunk(
                content=element_text,
                line_start=line_start,
                line_end=line_start + line_count - 1,
                chunk_type="block",
            ))

        return chunks if chunks else self._chunk_text(metadata.content)

    def _chunk_text(self, content: str) -> list[_RawChunk]:
        """Text-based fallback chunking by logical blocks (empty lines or size limit)."""
        lines = content.split("\n")
        chunks: list[_RawChunk] = []
        current_lines: list[str] = []
        chunk_start = 1

        def _flush(end_line: int) -> None:
            if current_lines:
                text = "\n".join(current_lines).rstrip()
                if text:
                    chunks.append(_RawChunk(
                        content=text,
                        line_start=chunk_start,
                        line_end=end_line,
                        chunk_type="text",
                    ))

        for i, line in enumerate(lines, start=1):
            current_lines.append(line)
            current_len = sum(len(l) + 1 for l in current_lines)

            if current_len >= self._max_chunk_chars:
                # Prefer splitting at blank lines
                if line.strip() == "":
                    _flush(i)
                    current_lines = []
                    chunk_start = i + 1
                else:
                    # Force split at nearest previous blank line, or here
                    split_at = None
                    for j in range(len(current_lines) - 1, -1, -1):
                        if current_lines[j].strip() == "":
                            split_at = j
                            break

                    if split_at is not None and split_at > 0:
                        before = current_lines[:split_at]
                        after = current_lines[split_at + 1:]
                        text = "\n".join(before).rstrip()
                        if text:
                            chunks.append(_RawChunk(
                                content=text,
                                line_start=chunk_start,
                                line_end=chunk_start + len(before) - 1,
                                chunk_type="text",
                            ))
                        chunk_start = chunk_start + split_at + 1
                        current_lines = after
                    else:
                        # No blank line found — hard split here
                        _flush(i)
                        current_lines = []
                        chunk_start = i + 1

        _flush(len(lines))

        return chunks

    def _split_large_chunk(self, chunk: _RawChunk) -> list[_RawChunk]:
        """Split an oversized chunk into smaller pieces by text boundaries."""
        sub_chunks = self._chunk_text(chunk.content)
        # Adjust line numbers relative to the original chunk
        for sc in sub_chunks:
            sc.line_start = chunk.line_start + sc.line_start - 1
            sc.line_end = chunk.line_start + sc.line_end - 1
            sc.chunk_type = chunk.chunk_type
        return sub_chunks


def _element_to_string(element: ET.Element) -> str:
    """Convert an ElementTree element back to an XML string."""
    return ET.tostring(element, encoding="unicode", short_empty_elements=True)
