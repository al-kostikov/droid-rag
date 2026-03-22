"""File parser for extracting metadata from source files (C-2.1)."""

from __future__ import annotations

import fnmatch
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from droid_rag.config import Config

logger = logging.getLogger(__name__)

# Patterns for extracting code structure from Kotlin/Java files
_KT_CLASS_RE = re.compile(
    r"^\s*(?:(?:abstract|open|data|sealed|inner|enum|annotation|private|internal|public|protected)\s+)*"
    r"class\s+(\w+)",
    re.MULTILINE,
)
_KT_INTERFACE_RE = re.compile(
    r"^\s*(?:(?:sealed|private|internal|public|protected|fun)\s+)*interface\s+(\w+)",
    re.MULTILINE,
)
_KT_FUN_RE = re.compile(
    r"^\s*(?:(?:override|suspend|private|internal|public|protected|inline|open|abstract)\s+)*"
    r"fun\s+(?:<[^>]+>\s+)?(\w+)",
    re.MULTILINE,
)
_KT_OBJECT_RE = re.compile(
    r"^\s*(?:(?:private|internal|public|protected)\s+)*(?:companion\s+)?object\s+(\w+)",
    re.MULTILINE,
)
_JAVA_CLASS_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|abstract|static|final)\s+)*class\s+(\w+)",
    re.MULTILINE,
)
_JAVA_INTERFACE_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|static)\s+)*interface\s+(\w+)",
    re.MULTILINE,
)
_JAVA_METHOD_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|static|final|abstract|synchronized|native|strictfp|override)\s+)*"
    r"(?:<[^>]+>\s+)?(?:\w+(?:<[^>]+>)?(?:\[\])*)\s+(\w+)\s*\(",
    re.MULTILINE,
)
_IMPORT_RE = re.compile(r"^\s*import\s+(.+)", re.MULTILINE)
_PACKAGE_RE = re.compile(r"^\s*package\s+([\w.]+)", re.MULTILINE)

# Language detection by extension
_EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".kt": "kotlin",
    ".java": "java",
    ".xml": "xml",
    ".gradle": "gradle",
    ".gradle.kts": "gradle",
    ".properties": "config",
    ".pro": "config",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".md": "markdown",
    ".txt": "text",
    ".rst": "text",
}


@dataclass
class FileMetadata:
    """Extracted metadata for a single source file."""

    file_path: str
    module: str = "root"
    language: str = "text"
    file_type: str = ""
    package_name: str | None = None
    imports: list[str] = field(default_factory=list)
    class_names: list[str] = field(default_factory=list)
    function_names: list[str] = field(default_factory=list)
    interface_names: list[str] = field(default_factory=list)
    content: str = ""


class FileParser:
    """Parses source files and extracts metadata (C-2.1).

    Detects supported file types, skips binary/invalid-encoding files,
    extracts code structure metadata and git blame information.
    """

    def __init__(self, config: Config, project_path: Path | None = None) -> None:
        self._config = config
        self._project_path = project_path or Path(config.project_path)
        self._supported_extensions = set(config.supported_extensions)
        self._skip_patterns = config.skip_patterns

    def is_supported(self, file_path: Path) -> bool:
        """Check if a file has a supported extension."""
        name = file_path.name
        # Check compound extensions first (e.g. .gradle.kts)
        for ext in self._supported_extensions:
            if name.endswith(ext):
                return True
        return False

    def should_skip(self, file_path: Path) -> bool:
        """Check if a file matches any skip pattern."""
        rel = str(file_path.relative_to(self._project_path))
        for pattern in self._skip_patterns:
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(rel, f"*/{pattern}"):
                return True
            # Directory patterns: check if any path component matches
            if pattern.endswith("/"):
                dir_name = pattern.rstrip("/")
                if f"/{dir_name}/" in f"/{rel}" or rel.startswith(f"{dir_name}/"):
                    return True
        return False

    def discover_files(self) -> list[Path]:
        """Walk the project directory and return all supported, non-skipped files."""
        files: list[Path] = []
        for path in sorted(self._project_path.rglob("*")):
            if not path.is_file():
                continue
            if path.parts and ".git" in path.parts:
                continue
            if self.should_skip(path):
                continue
            if self.is_supported(path):
                files.append(path)
        return files

    def parse_file(self, file_path: Path) -> FileMetadata | None:
        """Parse a single file and extract all metadata.

        Returns None if the file is binary or has invalid encoding.
        """
        rel_path = str(file_path.relative_to(self._project_path))

        # Detect language and file type
        file_type = self._get_file_type(file_path)
        language = _EXTENSION_TO_LANGUAGE.get(file_type, "text")

        # Read content, skip binary/invalid encoding
        try:
            content = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            logger.warning("Skipping file with invalid encoding: %s", rel_path)
            return None
        except OSError as e:
            logger.warning("Skipping unreadable file %s: %s", rel_path, e)
            return None

        # Check for binary content (null bytes)
        if "\x00" in content:
            logger.warning("Skipping binary file: %s", rel_path)
            return None

        # Detect module (C-2.15)
        module = self._detect_module(file_path)

        # Extract code structure
        package_name = None
        imports: list[str] = []
        class_names: list[str] = []
        function_names: list[str] = []
        interface_names: list[str] = []

        if language in ("kotlin", "java"):
            package_name, imports, class_names, function_names, interface_names = (
                self._extract_code_metadata(content, language)
            )

        return FileMetadata(
            file_path=rel_path,
            module=module,
            language=language,
            file_type=file_type,
            package_name=package_name,
            imports=imports,
            class_names=class_names,
            function_names=function_names,
            interface_names=interface_names,
            content=content,
        )

    def _get_file_type(self, file_path: Path) -> str:
        """Get the file type extension, handling compound extensions."""
        name = file_path.name
        if name.endswith(".gradle.kts"):
            return ".gradle.kts"
        return file_path.suffix

    def _detect_module(self, file_path: Path) -> str:
        """Detect the Gradle module by walking up to find build.gradle[.kts] (C-2.15)."""
        current = file_path.parent
        while current != self._project_path.parent:
            if (current / "build.gradle").exists() or (current / "build.gradle.kts").exists():
                if current == self._project_path:
                    return "root"
                try:
                    return str(current.relative_to(self._project_path))
                except ValueError:
                    return "root"
            current = current.parent
        return "root"

    def _extract_code_metadata(
        self, content: str, language: str
    ) -> tuple[str | None, list[str], list[str], list[str], list[str]]:
        """Extract package, imports, class/function/interface names from code."""
        # Package
        package_match = _PACKAGE_RE.search(content)
        package_name = package_match.group(1) if package_match else None

        # Imports
        imports = [m.group(1).strip().rstrip(";") for m in _IMPORT_RE.finditer(content)]

        # Classes, functions, interfaces
        if language == "kotlin":
            class_names = [m.group(1) for m in _KT_CLASS_RE.finditer(content)]
            # Include objects as classes
            class_names.extend(m.group(1) for m in _KT_OBJECT_RE.finditer(content))
            function_names = [m.group(1) for m in _KT_FUN_RE.finditer(content)]
            interface_names = [m.group(1) for m in _KT_INTERFACE_RE.finditer(content)]
        else:  # java
            class_names = [m.group(1) for m in _JAVA_CLASS_RE.finditer(content)]
            function_names = [m.group(1) for m in _JAVA_METHOD_RE.finditer(content)]
            interface_names = [m.group(1) for m in _JAVA_INTERFACE_RE.finditer(content)]

        return package_name, imports, class_names, function_names, interface_names

