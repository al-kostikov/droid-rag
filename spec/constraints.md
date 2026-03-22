# Technical Constraints: RAG System for Android Project

> Derived from [requirements.md](requirements.md) and [acceptance_criteria.md](acceptance_criteria.md)

---

## 1. Project Structure

### MUST

- **C-1.1** Follow the package layout defined in [requirements.md §6](requirements.md):
  ```
  droid_rag/
  ├── pyproject.toml
  ├── src/
  │   └── droid_rag/           # Root Python package
  │       ├── __init__.py
  │       ├── indexer/      # parser.py, chunker.py, embedder.py
  │       ├── storage/      # chroma_store.py
  │       ├── mcp_server/   # server.py
  │       └── cli/          # commands.py
  ├── hooks/                # post-merge
  ├── config/               # default.yaml
  └── tests/
  ```
  Import scheme: `from droid_rag.indexer.parser import FileParser`. Configure `src/` as package root in `pyproject.toml`.
- **C-1.2** Every package under `src/droid_rag/` MUST have an `__init__.py`.
- **C-1.3** Use `pyproject.toml` as the single source for project metadata, dependencies, and build configuration. Do not use `setup.py` or `setup.cfg`.
- **C-1.4** Database files MUST be stored under `.rag/chroma_db/` relative to the target Android project root ([FR-2.2](requirements.md), [AC-2.2](acceptance_criteria.md)).
- **C-1.5** Configuration file MUST reside at `config/default.yaml` and be the single source for all tunable parameters (paths, model name, chunk size, batch size).

### SHOULD

- **C-1.6** Keep each module focused on a single responsibility — one public entry point per module file.
- **C-1.7** Tests SHOULD mirror the `src/` structure: `tests/indexer/`, `tests/storage/`, `tests/mcp_server/`, `tests/cli/`.

### MUST NOT

- **C-1.8** MUST NOT place any runtime code outside the `src/` directory (except `hooks/` and CLI entry point).
- **C-1.9** MUST NOT commit the `.rag/` directory or any ChromaDB data files to git ([NFR-2](requirements.md), [AC-7.1](acceptance_criteria.md)).

---

## 2. Component Design

### MUST

- **C-2.1** `parser.py` — Implement a `FileParser` class responsible for:
  - Detecting supported file types ([FR-1.1](requirements.md))
  - Extracting metadata: file path, module name, class/function/interface names, imports ([FR-1.2](requirements.md))
  - Skipping binary files and files with invalid encoding gracefully ([AC-1.1.2](acceptance_criteria.md), [AC-1.1.3](acceptance_criteria.md))

- **C-2.2** `chunker.py` — Implement a `CodeChunker` class that:
  - Uses tree-sitter for AST-based chunking of `.kt` and `.java` files ([FR-1.3](requirements.md))
  - Uses XML-aware chunking for `.xml` files (split by top-level elements using `xml.etree.ElementTree`) to produce semantically meaningful chunks (e.g., per layout view, per resource entry)
  - Falls back to text-based chunking for other non-code files (`.md`, `.yaml`, configs)
  - Preserves context (file path, package, imports) in every chunk ([AC-1.3.2](acceptance_criteria.md))
  - Accepts configurable chunk size (default ~512 tokens) ([AC-1.3.3](acceptance_criteria.md))
  - Streams large files (>10K lines) instead of loading them entirely into memory ([AC-1.3.4](acceptance_criteria.md))

- **C-2.3** `embedder.py` — Implement an `Embedder` class that:
  - Wraps `sentence-transformers` model loading and inference
  - Auto-detects MPS availability and uses it; falls back to CPU with a log notice ([FR-3.2](requirements.md), [FR-3.3](requirements.md), [AC-3.1](acceptance_criteria.md), [AC-3.2](acceptance_criteria.md))
  - Catches `OutOfMemoryError` and exits with a user-friendly message suggesting a lighter model or smaller batch size ([AC-3.3](acceptance_criteria.md))

- **C-2.4** `chroma_store.py` — Implement a `ChromaStore` class that:
  - Initializes ChromaDB in **embedded mode only** — no client-server ([FR-2.1](requirements.md), [AC-2.1](acceptance_criteria.md))
  - Provides methods: `add_chunks`, `delete_by_file`, `delete_by_module`, `query_semantic`, `query_by_metadata`
  - Supports metadata filtering on: `file_type`, `module`, `language`, `file_path` ([FR-2.3](requirements.md), [AC-2.3](acceptance_criteria.md))
  - Returns a clear error message when the database is unavailable ([AC-2.4](acceptance_criteria.md))

- **C-2.5** `server.py` — MCP server MUST expose exactly seven tools: `search_code`, `find_class`, `find_function`, `find_module`, `find_dependencies`, `search_by_metadata`, `get_file_context` ([FR-4.1](requirements.md)).
  - Every tool response MUST include `file_path` and `line_number` for each returned chunk ([FR-4.3](requirements.md), [AC-4.8.3](acceptance_criteria.md))
  - Tools returning no results MUST return an empty result set, not an error ([AC-4.1.2](acceptance_criteria.md), [AC-4.2.2](acceptance_criteria.md))

- **C-2.6** `commands.py` — CLI MUST provide at minimum six commands:
  - `rag index` — full indexation ([AC-1.1.1](acceptance_criteria.md))
  - `rag reindex` — drop and rebuild the entire index ([AC-5.3.1](acceptance_criteria.md))
  - `rag update` — manual incremental update (same logic as post-merge hook: detect changes via `git diff`, update only affected files) ([AC-5.3.2](acceptance_criteria.md))
  - `rag status` — display index statistics (file count, chunk count, last update time)
  - `rag setup` — initial project setup: create `.rag/` directory, install git hook, validate dependencies ([AC-7.3](acceptance_criteria.md))
  - `rag serve` — start the MCP server (stdio transport) for Claude Code integration ([AC-4.8.1](acceptance_criteria.md))

- **C-2.7** Incremental update logic MUST:
  - Determine changed files via `git diff --name-only <base> HEAD`, where `<base>` is the saved commit hash from `.rag/last_indexed_commit` (preferred), falling back to `ORIG_HEAD` if the file does not exist ([FR-5.2](requirements.md))
  - Validate the saved commit hash before using it (verify it exists in the repo); fall back to `ORIG_HEAD` if invalid ([AC-5.5.4](acceptance_criteria.md))
  - Delete stale chunks for modified/deleted files before adding new ones ([AC-5.2.2](acceptance_criteria.md), [AC-5.2.3](acceptance_criteria.md))
  - Handle entire module deletions ([AC-5.2.4](acceptance_criteria.md))
  - Be a no-op when no supported files changed ([AC-5.2.5](acceptance_criteria.md))
- **C-2.17** Commit tracking: after successful `full_index`, `reindex`, or `incremental_update`, the system MUST save the current HEAD commit hash to `.rag/last_indexed_commit` ([FR-5.6](requirements.md), [AC-5.5.1–AC-5.5.3](acceptance_criteria.md)). The file MUST contain only the 40-character hex SHA followed by a newline.

- **C-2.8** Concurrency protection: use a file lock (e.g., `fcntl.flock` or `filelock` library) to prevent parallel indexing. A second process MUST detect the lock, skip execution, and log a warning ([AC-5.4.1](acceptance_criteria.md)).
- **C-2.16** Indexing commands MUST handle `KeyboardInterrupt` (Ctrl+C) gracefully: release the file lock, log a message, and exit without corrupting the database. Partial indexing results SHOULD be discarded (not committed to ChromaDB) to maintain index consistency.

### SHOULD

- **C-2.9** Define a `Chunk` dataclass (or Pydantic model) as the shared data structure between indexer, storage, and MCP server.

  **Core fields** (stored as ChromaDB document + metadata):
  | Field | Type | ChromaDB mapping | Description |
  |---|---|---|---|
  | `id` | `str` | document ID | Unique chunk identifier (e.g., `file_path:line_start`) |
  | `content` | `str` | document text | The chunk content (code/text) |
  | `file_path` | `str` | metadata (filterable) | Absolute or project-relative path |
  | `line_start` | `int` | metadata (filterable) | First line number of the chunk |
  | `line_end` | `int` | metadata (filterable) | Last line number of the chunk |
  | `module` | `str` | metadata (filterable) | Gradle module name (see C-2.15) |
  | `language` | `str` | metadata (filterable) | File language/type: `kotlin`, `java`, `xml`, `gradle`, `yaml`, `markdown`, `text`, `config` |
  | `chunk_type` | `str` | metadata (filterable) | One of: `class`, `function`, `interface`, `block`, `text` |
  | `file_type` | `str` | metadata (filterable) | File extension (e.g., `.kt`, `.java`) |

  **Context fields** (stored in document text as a header, not as separate metadata):
  | Field | Type | Description |
  |---|---|---|
  | `package_name` | `str \| None` | Package declaration (Kotlin/Java) |
  | `imports` | `list[str]` | Relevant imports — serialized as newline-joined string in document header |
  | `class_names` | `list[str]` | Class names defined in this chunk — serialized as comma-joined string in metadata |
  | `function_names` | `list[str]` | Function names defined in this chunk — serialized as comma-joined string in metadata |
  | `interface_names` | `list[str]` | Interface names defined in this chunk — serialized as comma-joined string in metadata |

  > **ChromaDB limitation**: metadata values must be `str`, `int`, `float`, or `bool`. List fields (`class_names`, `function_names`, `interface_names`) MUST be serialized as comma-separated strings for storage (e.g., `"UserRepository,UserDao"`). Deserialize on read.
- **C-2.15** **Module definition**: A "module" is a directory that contains a `build.gradle` or `build.gradle.kts` file. The module name is the directory name relative to the project root (e.g., `app`, `feature/auth`, `core/network`). Files are assigned to the nearest parent module. Files outside any module are assigned to the `root` module. The `parser.py` MUST implement module detection by walking up the directory tree from each file to find the nearest `build.gradle[.kts]`.
- **C-2.10** Use dependency injection: `ChromaStore`, `Embedder`, and config should be injected into components, not instantiated internally. This enables testing with mocks.
- **C-2.11** `server.py` SHOULD use the official `mcp` Python SDK for protocol handling.

### MUST NOT

- **C-2.12** MUST NOT start a ChromaDB server process. Embedded mode only.
- **C-2.13** MUST NOT make network calls during indexing or querying (all operations are local).
- **C-2.14** MUST NOT silently swallow errors — every skipped file or degraded operation MUST produce a log entry.

---

## 3. Technology Decisions

### MUST

- **C-3.1** Python >= 3.10 ([Assumption §8.2](requirements.md)).
- **C-3.2** Dependencies as specified in [requirements.md §7](requirements.md):
  | Package | Version constraint | Purpose |
  |---|---|---|
  | `chromadb` | latest stable | Vector DB (embedded) |
  | `sentence-transformers` | latest stable | Embeddings |
  | `mcp` | latest stable | MCP SDK |
  | `tree-sitter` | >=0.21 | AST parsing framework |
  | `tree-sitter-languages` | latest stable | Pre-built grammars bundle (includes Kotlin, Java, and others) |
  | `gitpython` | latest stable | Git operations |
  | `pyyaml` | latest stable | Config loading |
  | `click` | latest stable | CLI framework |
  | `torch` | latest stable | Backend for sentence-transformers |

- **C-3.3** Default embedding model: `all-MiniLM-L6-v2`. MUST be configurable in `config/default.yaml` ([FR-3.1](requirements.md)).
- **C-3.4** ChromaDB collection name and storage path MUST be configurable via `config/default.yaml`.
- **C-3.5** Use `pyproject.toml` with a build backend (e.g., `hatchling` or `setuptools`) for packaging. Installation via `pip install .` or `poetry install` MUST work ([AC-7.2](acceptance_criteria.md)).

### SHOULD

- **C-3.6** Pin major versions of critical dependencies (`chromadb`, `sentence-transformers`, `mcp`) in `pyproject.toml` to avoid breaking changes.
- **C-3.7** Use `logging` stdlib module for all log output. Configure log level via `config/default.yaml` or environment variable.
- **C-3.8** Use `filelock` library (cross-platform) rather than `fcntl.flock` for the indexing lock.

### MUST NOT

- **C-3.9** MUST NOT require Docker, a running database server, or any external service.
- **C-3.10** MUST NOT use `langchain`, `llama-index`, or other RAG frameworks. This system is built from the specified components directly.
- **C-3.11** MUST NOT use deprecated tree-sitter Python bindings (pre-0.21 API). Use the new `tree_sitter.Language` / `tree_sitter.Parser` API.

---

## 4. Code Style

### MUST

- **C-4.1** Follow PEP 8 naming conventions: `snake_case` for functions/variables/modules, `PascalCase` for classes.
- **C-4.2** Add type hints to all public function signatures and class attributes.
- **C-4.3** Use `pathlib.Path` instead of string-based path manipulation.
- **C-4.4** All configuration values MUST be loaded from `config/default.yaml` — no hardcoded paths, model names, or magic numbers in source code. Constants that are truly fixed (e.g., supported file extensions list) may be defined as module-level constants.
- **C-4.5** Use structured logging with context (file path, chunk count, duration) — not bare `print()` statements.

### SHOULD

- **C-4.6** Prefer dataclasses or Pydantic models for structured data over raw dicts.
- **C-4.7** Keep functions under 50 lines. Extract helper methods when logic grows.
- **C-4.8** Use `contextlib.contextmanager` or `__enter__`/`__exit__` for resource management (DB connections, file locks).
- **C-4.9** Prefer `Enum` for fixed sets of values (e.g., file types, chunk types).

### MUST NOT

- **C-4.10** MUST NOT use `print()` for operational output — use `logging` or `click.echo` (CLI only).
- **C-4.11** MUST NOT use `os.path` — use `pathlib` exclusively.
- **C-4.12** MUST NOT use wildcard imports (`from module import *`).
- **C-4.13** MUST NOT store secrets, tokens, or credentials anywhere in the codebase.

---

## 5. Testing Strategy

### MUST

- **C-5.1** Use `pytest` as the test framework.
- **C-5.2** Unit tests MUST cover:
  - **Parser**: correct metadata extraction for each supported file type; binary/invalid file skipping ([AC-1.1.1–AC-1.1.4](acceptance_criteria.md), [AC-1.2.1](acceptance_criteria.md))
  - **Chunker**: logical boundary detection for Kotlin/Java; context preservation; configurable chunk size; large file handling ([AC-1.3.1–AC-1.3.4](acceptance_criteria.md))
  - **Embedder**: device selection (MPS vs CPU fallback); OOM handling ([AC-3.1–AC-3.3](acceptance_criteria.md))
  - **ChromaStore**: add/delete/query operations; metadata filtering; unavailable DB error ([AC-2.1–AC-2.4](acceptance_criteria.md))
  - **Incremental update**: new/modified/deleted file detection; module deletion; no-op on no changes ([AC-5.2.1–AC-5.2.5](acceptance_criteria.md))
  - **File lock**: concurrent indexing prevention ([AC-5.4.1](acceptance_criteria.md))

- **C-5.3** Integration tests MUST cover:
  - Full `rag index` on a sample Android project fixture (small, ~10 files)
  - Each MCP tool returning correct results with file paths and line numbers ([AC-4.1.1–AC-4.7.1](acceptance_criteria.md))
  - End-to-end: index → query → verify result contains expected code

- **C-5.4** Provide a `tests/fixtures/` directory with a minimal Android project structure (2-3 Kotlin files, 1 Java file, 1 build.gradle.kts, 1 AndroidManifest.xml, 1 README.md) for deterministic testing.

### SHOULD

- **C-5.5** Mock the embedding model in storage/MCP tests (use fixed vectors) to keep tests fast.
- **C-5.7** Add performance benchmarks for:
  - Full index time on the fixture project
  - Single query response time
- **C-5.8** Target ≥80% line coverage for `src/` packages.
- **C-5.9** Use `pytest` markers to separate `unit`, `integration`, and `benchmark` tests so they can be run independently.

### MUST NOT

- **C-5.10** MUST NOT require the real Android project repository to run tests. All tests MUST use the fixtures.
- **C-5.11** MUST NOT require network access to run tests.
- **C-5.12** MUST NOT leave test artifacts (ChromaDB files, lock files) after test runs — use `tmp_path` fixture for all file I/O.

---

## 6. Configuration Schema

The `config/default.yaml` MUST support at minimum these fields:

```yaml
# Target project
project_path: "/path/to/android/project"
branch: "develop"

# Indexing
supported_extensions:
  - ".kt"
  - ".java"
  - ".xml"
  - ".gradle"       # matches build.gradle, settings.gradle
  - ".gradle.kts"   # matches build.gradle.kts, settings.gradle.kts
  - ".properties"
  - ".pro"
  - ".yml"
  - ".yaml"
  - ".md"
  - ".txt"
  - ".rst"

skip_patterns:
  - "build/"
  - ".gradle/"
  - ".idea/"
  - "*.apk"
  - "*.so"
  - "*.png"
  - "*.jpg"

chunk_size_tokens: 512

# Embeddings
embedding_model: "all-MiniLM-L6-v2"
embedding_batch_size: 32
device: "auto"  # "auto" = MPS if available, else CPU | "mps" | "cpu"

# Storage
chroma_db_path: ".rag/chroma_db"
collection_name: "android_codebase"

# Logging
log_level: "INFO"

# Lock
lock_file_path: ".rag/indexing.lock"
```

---

## 7. Git Hook Constraints

- **C-7.1** The `hooks/post-merge` script MUST check the current branch name and only proceed if it is `develop` ([AC-5.1.2](acceptance_criteria.md)).
- **C-7.2** The hook MUST be a shell script (`#!/bin/bash`) that invokes `rag update`. The incremental update logic uses the saved last indexed commit from `.rag/last_indexed_commit` as the diff base. Falls back to `ORIG_HEAD` (set by git during merge) when no saved commit exists.
- **C-7.3** A setup command (e.g., `rag setup`) MUST install the hook by symlinking or copying to the target project's `.git/hooks/post-merge`.
- **C-7.4** The hook MUST NOT block the git operation — run indexing asynchronously or accept that it runs synchronously but quickly (<30s per [AC-6.2](acceptance_criteria.md)).

---

## 8. MCP Server Integration Constraints

- **C-8.1** The MCP server MUST use stdio transport (not HTTP) for Claude Code compatibility.
- **C-8.2** The server MUST be configurable in Claude Code via `.claude/settings.json` `mcpServers` section ([FR-4.2](requirements.md)).
- **C-8.3** Example configuration that MUST work:
  ```json
  {
    "mcpServers": {
      "droid-rag": {
        "command": "python",
        "args": ["-m", "droid_rag.mcp_server.server"],
        "cwd": "/path/to/droid_rag"
      }
    }
  }
  ```
  Note: requires `pip install -e .` (or `pip install .`) so that the `droid_rag` package is importable.
- **C-8.4** The server MUST load ChromaDB and the embedding model once at startup, not per-request.
- **C-8.5** All tool input parameters MUST have clear descriptions in their MCP schema for Claude Code discoverability ([AC-4.8.2](acceptance_criteria.md)).
