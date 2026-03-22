# Droid RAG — RAG System for Android Projects

Local RAG system for large Android mono-repos, integrated with Claude Code via MCP Server. Indexes Kotlin/Java/XML/Gradle sources into ChromaDB with code-aware chunking and exposes 7 search tools through the MCP protocol.

---

## How It Works

### What is RAG?

**RAG (Retrieval-Augmented Generation)** is a technique that gives AI models access to external knowledge without stuffing everything into the prompt. Instead of feeding all codebase to the AI (which is physically impossible — it would be hundreds of millions of tokens), RAG retrieves only the few most relevant pieces of code for each query.

Think of it as a search engine that the AI can call on demand: "find me the code that handles network retries" returns the 10 most relevant code fragments, not the entire repository.

### Pipeline Overview

```
  Your Android Codebase                         Claude Code
  (100500+ files)                               (AI Agent)
        │                                            │
        ▼                                            │
  ┌───────────┐    Parses code using              │
  │  Parser    │    tree-sitter AST                  │
  └─────┬─────┘                                      │
        ▼                                            │
  ┌───────────┐    Splits into semantic              │
  │  Chunker   │    units (classes,                   │
  │            │    functions, blocks)                │
  └─────┬─────┘                                      │
        ▼                                            │
  ┌───────────┐    Converts text → vectors           │
  │  Embedder  │    (384-dim float arrays)            │
  │            │    via sentence-transformers         │
  └─────┬─────┘                                      │
        ▼                                            │
  ┌───────────┐    Stores vectors +                  │
  │  ChromaDB  │    metadata locally                  │
  │            │    (.rag/chroma_db/)                 │
  └─────┬─────┘                                      │
        │                                            │
        └──────────► MCP Server ◄────────────────────┘
                     (7 tools)      "find_class UserRepository"
                         │          "search_code network retry"
                         ▼
                   Returns top-N
                   relevant chunks
                   with file paths
                   and line numbers
```

### Key Concepts

**Code-aware chunking** — naive text splitting (e.g., every 500 characters) breaks code in the middle of functions, losing context. Droid RAG uses [tree-sitter](https://tree-sitter.github.io/) to parse the AST (Abstract Syntax Tree) of Kotlin and Java files and splits at logical boundaries: one chunk = one class, one function, or one interface. Each chunk retains its file path, package declaration, and imports as context.

**Embeddings** — an embedding model (sentence-transformers `all-MiniLM-L6-v2`) converts each chunk of text into a 384-dimensional vector of floating-point numbers. Semantically similar code gets similar vectors. When you search for "network retry logic", the query is also converted to a vector, and ChromaDB finds the stored chunks whose vectors are closest (cosine similarity).

**MCP (Model Context Protocol)** — a standard protocol that lets AI agents (like Claude Code) call external tools. Droid RAG runs as a local MCP server over stdio and exposes 7 search tools that Claude Code can invoke directly during a conversation.

**Incremental updates** — after the initial full index, subsequent updates only process files that changed since the last indexed commit (`git diff`). A `post-merge` git hook automates this after every `git pull` on the develop branch.

---

## Features

- **Code-aware chunking** — tree-sitter AST splitting for Kotlin/Java, XML element splitting, text fallback
- **Metadata extraction** — package, imports, classes, functions, interfaces, Gradle module detection
- **Semantic search** — sentence-transformers embeddings (all-MiniLM-L6-v2) with MPS/CPU auto-detection
- **7 MCP tools** — search_code, find_class, find_function, find_module, find_dependencies, search_by_metadata, get_file_context
- **Incremental updates** — post-merge git hook auto-updates index on `develop` branch; tracks last indexed commit in `.rag/last_indexed_commit`
- **Concurrency safe** — file-lock prevents parallel indexing

## Requirements

- Python >= 3.10
- macOS (MPS acceleration on Apple Silicon) or Linux/Windows (CPU fallback)

## Installation

```bash
# Clone the project
git clone <repo-url>
cd droid-rag

# Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install the package
pip install -e .

# With dev dependencies (pytest, benchmarks)
pip install -e ".[dev]"
```

> **Note:** Always activate the virtual environment before running `rag` commands:
> ```bash
> source .venv/bin/activate
> ```

## Quick Start

### 1. Create a config file

Create `rag_config.yaml` for your Android project:

```yaml
project_path: "/path/to/your/android-project"
branch: "develop"

supported_extensions:
  - ".kt"
  - ".java"
  - ".xml"
  - ".gradle"
  - ".gradle.kts"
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
embedding_model: "all-MiniLM-L6-v2"
embedding_batch_size: 32
device: "auto"

chroma_db_path: ".rag/chroma_db"
collection_name: "android_codebase"
log_level: "INFO"
lock_file_path: ".rag/indexing.lock"
```

### 2. Setup and index

```bash
# Initial setup — creates .rag/ directory, installs git hook, validates dependencies
rag setup --config rag_config.yaml

# Full index of the codebase
rag index --config rag_config.yaml

# Check index status
rag status --config rag_config.yaml
```

### 3. Configure Claude Code

Add to your `.claude/settings.json` (or `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "droid-rag": {
      "command": "/path/to/droid-rag/.venv/bin/python",
      "args": ["-m", "droid_rag.mcp_server"],
      "cwd": "/path/to/droid-rag",
      "env": {
        "DROID_RAG_CONFIG": "/path/to/your/rag_config.yaml"
      }
    }
  }
}
```

> **Important:** Use the full path to the venv `python` binary so Claude Code finds the installed `droid_rag` package. The `DROID_RAG_CONFIG` env var tells the MCP server which config to load.

Claude Code will now have access to all 7 RAG tools.

## CLI Commands

| Command | Description |
|---------|-------------|
| `rag index` | Full indexation of the codebase |
| `rag reindex` | Drop and rebuild the entire index |
| `rag update` | Incremental update (same as post-merge hook) |
| `rag status` | Display index statistics (chunks, files, modules, last commit) |
| `rag setup` | Create `.rag/` dir, install git hook, validate deps |
| `rag serve` | Start MCP server (stdio transport) |

All commands accept `--config <path>` for a custom config file. The option goes **after** the subcommand name (e.g., `rag index --config path.yaml`). Without it, `config/default.yaml` is used. You can also set the `DROID_RAG_CONFIG` environment variable instead.

## MCP Tools

### search_code
Semantic search across the indexed codebase. Returns ranked code chunks matching a natural-language query.

```
query: "network retry logic"    # required
n_results: 10                   # optional, default 10
module: "app"                   # optional, filter by Gradle module
```

### find_class
Find a class or interface by exact name.

```
class_name: "UserRepository"    # required
```

### find_function
Find a function or method by name.

```
function_name: "fetchUserProfile"  # required
```

### find_module
Get structure and files of a Gradle module.

```
module_name: "app"              # required
```

### find_dependencies
Find imports for a file/class, or Gradle dependencies for a module.

```
target: "path/to/File.kt"      # required
type: "imports"                 # "imports" (default) or "gradle"
```

### search_by_metadata
Search chunks by metadata filters.

```
file_type: ".kt"               # optional
module: "core"                  # optional
language: "kotlin"              # optional
chunk_type: "class"             # optional
```

### get_file_context
Get all indexed chunks of a file, sorted by line number.

```
file_path: "app/src/main/kotlin/com/example/UserRepository.kt"  # required
```

All tools return results with `file_path` and `line_number` for every chunk.

## Automatic Incremental Updates

The `rag setup` command installs a `post-merge` git hook that:

1. Checks if the current branch is `develop`
2. If yes, runs `rag update` to incrementally re-index changed files
3. Handles added, modified, and deleted files (including full module removal)

This keeps the index in sync after every `git pull` on the develop branch.

### Commit Tracking

After any indexing operation (`index`, `reindex`, `update`), the system saves the current HEAD commit hash to `.rag/last_indexed_commit`. On the next `rag update`, the diff is computed from this saved commit — not from `ORIG_HEAD`. This means incremental updates work correctly regardless of how many pulls or commits happened since the last indexing.

If the saved commit is missing or invalid, the system falls back to `ORIG_HEAD`.

## Configuration Reference

| Field | Default | Description |
|-------|---------|-------------|
| `project_path` | — | Path to the Android project root |
| `branch` | `"develop"` | Branch for post-merge hook trigger |
| `supported_extensions` | `.kt`, `.java`, `.xml`, etc. | File types to index |
| `skip_patterns` | `build/`, `.gradle/`, `.idea/` | Glob patterns to skip |
| `chunk_size_tokens` | `512` | Target chunk size in tokens |
| `embedding_model` | `"all-MiniLM-L6-v2"` | Sentence-transformers model name |
| `embedding_batch_size` | `32` | Batch size for embedding |
| `device` | `"auto"` | `"auto"` (MPS if available), `"mps"`, or `"cpu"` |
| `chroma_db_path` | `".rag/chroma_db"` | ChromaDB storage path (relative to project) |
| `collection_name` | `"android_codebase"` | ChromaDB collection name |
| `log_level` | `"INFO"` | Logging level |
| `lock_file_path` | `".rag/indexing.lock"` | File lock path (relative to project) |

## Running Tests

```bash
# Activate the virtual environment first
source .venv/bin/activate

# All tests
pytest tests/ -v

# Unit tests only
pytest tests/ -v -m unit

# Integration tests only
pytest tests/ -v -m integration

# Benchmarks only
pytest tests/ -v -m benchmark
```

## Project Structure

```
src/droid_rag/
├── config.py              # Config dataclass + YAML loader
├── models.py              # Chunk dataclass with ChromaDB serialization
├── logging_setup.py       # Structured logging setup
├── locking.py             # File-lock for concurrent indexing protection
├── indexer/
│   ├── parser.py          # File discovery + metadata extraction
│   ├── chunker.py         # AST/XML/text chunking
│   ├── embedder.py        # Sentence-transformers wrapper
│   └── updater.py         # Full/incremental index orchestration
├── storage/
│   └── chroma_store.py    # ChromaDB embedded client
├── mcp_server/
│   ├── server.py          # MCP server with 7 tools
│   └── __main__.py        # Entry point for python -m
└── cli/
    └── commands.py        # Click CLI with 6 commands
```
