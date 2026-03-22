"""Chunk data model for Droid RAG (C-2.9)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Chunk:
    """Shared data structure between indexer, storage, and MCP server.

    Core fields are stored as ChromaDB document + metadata.
    Context fields are stored in the document text header.
    """

    # Core fields
    id: str
    content: str
    file_path: str
    line_start: int
    line_end: int
    module: str = "root"
    language: str = "text"
    chunk_type: str = "text"
    file_type: str = ""

    # Context fields
    package_name: str | None = None
    imports: list[str] = field(default_factory=list)
    class_names: list[str] = field(default_factory=list)
    function_names: list[str] = field(default_factory=list)
    interface_names: list[str] = field(default_factory=list)

    def to_chroma_metadata(self) -> dict[str, str | int | float | bool]:
        """Serialize to ChromaDB-compatible metadata dict.

        Lists are serialized as comma-separated strings per C-2.9 note.
        """
        return {
            "file_path": self.file_path,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "module": self.module,
            "language": self.language,
            "chunk_type": self.chunk_type,
            "file_type": self.file_type,
            "class_names": ",".join(self.class_names),
            "function_names": ",".join(self.function_names),
            "interface_names": ",".join(self.interface_names),
        }

    def to_chroma_document(self) -> str:
        """Build the document text with context header for ChromaDB storage."""
        header_parts: list[str] = []
        if self.file_path:
            header_parts.append(f"# File: {self.file_path}")
        if self.package_name:
            header_parts.append(f"# Package: {self.package_name}")
        if self.imports:
            header_parts.append("# Imports:\n" + "\n".join(f"#   {imp}" for imp in self.imports))

        if header_parts:
            return "\n".join(header_parts) + "\n\n" + self.content
        return self.content

    @classmethod
    def from_chroma(
        cls,
        doc_id: str,
        document: str,
        metadata: dict[str, str | int | float | bool],
    ) -> Chunk:
        """Deserialize a Chunk from ChromaDB storage.

        Comma-separated list fields are split back into lists.
        """

        def _split_csv(value: str) -> list[str]:
            return [v for v in value.split(",") if v] if value else []

        # Extract context from document header
        package_name: str | None = None
        imports: list[str] = []

        lines = document.split("\n")
        content_start = 0
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.startswith("# File: "):
                content_start = i + 1
            elif line.startswith("# Package: "):
                package_name = line.removeprefix("# Package: ")
                content_start = i + 1
            elif line.startswith("# Imports:"):
                content_start = i + 1
                i += 1
                while i < len(lines) and lines[i].startswith("#   "):
                    imports.append(lines[i].removeprefix("#   "))
                    content_start = i + 1
                    i += 1
                continue  # skip i += 1 at end
            elif line == "":
                content_start = i + 1
                break
            else:
                content_start = i
                break
            i += 1

        content = "\n".join(lines[content_start:])

        return cls(
            id=doc_id,
            content=content,
            file_path=str(metadata.get("file_path", "")),
            line_start=int(metadata.get("line_start", 0)),
            line_end=int(metadata.get("line_end", 0)),
            module=str(metadata.get("module", "root")),
            language=str(metadata.get("language", "text")),
            chunk_type=str(metadata.get("chunk_type", "text")),
            file_type=str(metadata.get("file_type", "")),
            package_name=package_name,
            imports=imports,
            class_names=_split_csv(str(metadata.get("class_names", ""))),
            function_names=_split_csv(str(metadata.get("function_names", ""))),
            interface_names=_split_csv(str(metadata.get("interface_names", ""))),
        )
