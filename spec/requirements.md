# Requirements: RAG System for Android Project

## 1. Overview

A local RAG system for a large Android project (mono-repository, 90,000+ files), integrated with Claude Code via MCP Server. The system automatically updates the index when changes occur on the `develop` branch.

---

## 2. Architecture Decisions (confirmed by stakeholder)

| Parameter | Decision |
|---|---|
| Repository | Single large mono-repository (90,000+ files) |
| Content to index | Source code + documentation + configs (CI/CD, ProGuard, manifests) |
| Claude Code integration | MCP Server (local) |
| Vector DB | ChromaDB (embedded mode) |
| Embedding model | Local, sentence-transformers (MPS acceleration on Apple Silicon) |
| Implementation language | Python |
| Update trigger | Git hook (post-merge) on develop branch |
| Update strategy | Incremental (via git diff from saved commit) |
| Query types | Full set: semantic + structural + dependency + metadata |
| Target platform | MacBook (Apple Silicon), 16-64 GB RAM |

---

## 3. Functional Requirements

### FR-1: Codebase Indexing
- **FR-1.1**: The system must parse and index files of the following types:
  - Source code: `.kt`, `.java`, `.xml` (layouts, resources)
  - Configuration: `build.gradle`, `build.gradle.kts`, `settings.gradle`, `gradle.properties`, `proguard-rules.pro`
  - Manifests: `AndroidManifest.xml`
  - CI/CD: `.yml`, `.yaml` (GitHub Actions, GitLab CI, etc.)
  - Documentation: `.md`, `.txt`, `.rst`
- **FR-1.2**: The system must extract metadata from files:
  - File path, module name
  - Class, function, and interface names (for Kotlin/Java)
  - Dependencies (imports)
- **FR-1.3**: The system must use a code-aware chunking strategy:
  - Split by logical units (class, function, configuration block)
  - Preserve context (file name, package, imports in each chunk)
  - Configurable chunk size (default ~512 tokens)

### FR-2: Vector Storage
- **FR-2.1**: Use ChromaDB in embedded mode (no separate server)
- **FR-2.2**: Database stored locally in the project directory (e.g., `.rag/chroma_db/`)
- **FR-2.3**: Support metadata filtering (file type, module, language)

### FR-3: Embedding Generation
- **FR-3.1**: Use sentence-transformers with a code model. Default: `all-MiniLM-L6-v2` (lightweight, general-purpose). For better code search quality, `microsoft/codebert-base` or another code-aware model is recommended — the model is configurable via `config/default.yaml`
- **FR-3.2**: MPS acceleration support on Apple Silicon
- **FR-3.3**: CPU fallback when MPS is unavailable

### FR-4: MCP Server
- **FR-4.1**: Implement an MCP server in Python with the following tools:

  | Tool | Description |
  |---|---|
  | `search_code` | Semantic code search (by meaning of query) |
  | `find_class` | Find a class/interface by name |
  | `find_function` | Find a function/method by name |
  | `find_module` | Get module structure and files |
  | `find_dependencies` | Find dependencies: for a file/class — import list; for a module — gradle dependencies |
  | `search_by_metadata` | Search by metadata (file type, module, language, chunk type) |
  | `get_file_context` | Get full file context with surrounding code |

- **FR-4.2**: The MCP server must run locally and be configured in Claude Code via `claude_desktop_config.json` or `.claude/settings.json`
- **FR-4.3**: Each tool must return relevant chunks with file path and line number

### FR-5: Automatic Updates
- **FR-5.1**: The `post-merge` git hook must trigger incremental re-indexing
- **FR-5.2**: Incremental update:
  - Determine changed files via `git diff --name-only <base> HEAD`, where `<base>` is the saved hash of the last indexed commit (`.rag/last_indexed_commit`), falling back to `ORIG_HEAD` if unavailable
  - Remove stale chunks for modified/deleted files
  - Add new chunks for modified/new files
- **FR-5.3**: Support manual full re-indexing via CLI command (`rag reindex`)
- **FR-5.4**: The hook must only trigger on merges into the `develop` branch
- **FR-5.5**: Support manual incremental update via CLI command (`rag update`)
- **FR-5.6**: After completing full indexing, re-indexing, or incremental update, the system must save the current HEAD commit hash to `.rag/last_indexed_commit`

---

## 4. Non-Functional Requirements

### NFR-1: Performance
- Initial full indexing: must complete in reasonable time (target: < 5 hours for 90,000+ files)
- Incremental update: < 30 seconds for a typical merge (10-50 changed files)
- Search query: response < 3 seconds

### NFR-2: Storage
- Database must be fully local
- DB data must be added to `.gitignore`

### NFR-3: Installation
- Simple installation via `pip install` or `poetry install`
- Minimal external dependencies
- Initial setup script

---

## 5. Edge Cases & Error Handling

| Scenario | Expected Behavior |
|---|---|
| Very large file (>10K lines) | Split into chunks by logical blocks, do not load entirely into memory |
| Binary files in repository | Skip (`.png`, `.jpg`, `.apk`, `.so`, etc.) |
| Files with invalid encoding | Skip with a warning in the log |
| ChromaDB unavailable during query | MCP tool returns an error with a human-readable message |
| Merge into non-develop branch | Hook does not trigger re-indexing |
| Parallel indexing attempt | Use file lock, do not start a second process |
| Deleted module/file | Remove corresponding chunks from the index |
| Empty repository / no indexable files | Create an empty database, output a warning |
| Insufficient RAM for model | Suggest a lighter model or reduced batch size |

---

## 6. Project Structure (proposed)

```
droid_rag/
├── pyproject.toml              # Dependencies and project configuration
├── src/
│   └── droid_rag/              # Root Python package (all imports: droid_rag.indexer.parser, etc.)
│       ├── __init__.py
│       ├── indexer/
│       │   ├── __init__.py
│       │   ├── parser.py       # File parsing and metadata extraction
│       │   ├── chunker.py      # Code-aware chunking
│       │   └── embedder.py     # Embedding generation
│       ├── storage/
│       │   ├── __init__.py
│       │   └── chroma_store.py # ChromaDB operations
│       ├── mcp_server/
│       │   ├── __init__.py
│       │   └── server.py       # MCP Server with tools
│       └── cli/
│           ├── __init__.py
│           └── commands.py     # CLI commands (index, reindex, update, status, setup, serve)
├── hooks/
│   └── post-merge              # Git hook script
├── config/
│   └── default.yaml            # Configuration (paths, model, chunk sizes)
└── tests/
    └── ...
```

> **Import scheme**: all modules live under the `droid_rag` package. Example import: `from droid_rag.indexer.parser import FileParser`. The `src/` directory is specified as the package root in `pyproject.toml` (via `[tool.setuptools.packages.find] where = ["src"]` or equivalent for the chosen build backend).

---

## 7. Dependencies

| Package | Purpose |
|---|---|
| `chromadb` | Vector database |
| `sentence-transformers` | Embedding generation |
| `mcp` | MCP SDK for Python |
| `tree-sitter` + `tree-sitter-languages` | Code parsing for code-aware chunking (includes Kotlin and Java grammars) |
| `gitpython` | Git operations (diff) |
| `pyyaml` | Configuration loading |
| `click` | CLI framework |
| `torch` | Backend for sentence-transformers (MPS on Apple Silicon) |

---

## 8. Implicit Assumptions (identified during analysis)

1. **Git is installed and configured** — the system depends on git for change detection (incremental update)
2. **Python 3.10+** — required for ChromaDB and MCP SDK
3. **Sufficient disk space** — ChromaDB + sentence-transformers model (~500MB-1GB)
4. **Single user** — the system is designed for local use by a single developer
5. **The develop branch exists and is actively used** — as the main integration branch
6. **The Android project uses a standard structure** — Gradle modules, standard file layout

---

## 9. Out of Scope (at this stage)

- Cloud deployment
- Multi-user access
- Git history indexing (commits, PRs)
- Web UI for RAG management
- Support for multiple repositories simultaneously
- Fine-tuning the embedding model

---

## 10. Acceptance Criteria

1. After running `rag index`, the entire codebase is indexed in ChromaDB
2. The MCP server starts and is accessible to Claude Code
3. Claude Code can perform semantic code search via MCP tool
4. Claude Code can find a class/function by name via MCP tool
5. After `git pull` on the develop branch, incremental re-indexing triggers automatically
6. Incremental re-indexing correctly handles added, modified, and deleted files
7. All tools return results with file paths and line numbers
