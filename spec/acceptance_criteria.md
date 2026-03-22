# Acceptance Criteria: RAG System for Android Project

---

## 1. Indexing (FR-1)

### 1.1 File Type Support

**AC-1.1.1** Happy path — supported file types
WHEN the repository contains files of types `.kt`, `.java`, `.xml`, `build.gradle`, `build.gradle.kts`, `settings.gradle`, `gradle.properties`, `proguard-rules.pro`, `AndroidManifest.xml`, `.yml`, `.yaml`, `.md`, `.txt`, `.rst`
THEN the user runs the `rag index` command
SHALL index every file of a supported type and report the total number of indexed files.

**AC-1.1.2** Edge case — binary files
WHEN the repository contains binary files (`.png`, `.jpg`, `.apk`, `.so`)
THEN the user runs the `rag index` command
SHALL skip all binary files without errors and not create any chunks for them.

**AC-1.1.3** Edge case — files with invalid encoding
WHEN the repository contains a file with an unreadable or invalid encoding
THEN the system attempts to index that file
SHALL skip the file, log a warning with the file path, and continue indexing remaining files.

**AC-1.1.4** Edge case — empty repository
WHEN the repository contains no files matching supported types
THEN the user runs the `rag index` command
SHALL create an empty database and output a warning that no indexable files were found.

### 1.2 Metadata Extraction

**AC-1.2.1** Happy path — metadata fields
WHEN a Kotlin or Java file is indexed
THEN the system processes it
SHALL extract and store: file path, module name, class names, function names, interface names, and imports.

### 1.3 Code-Aware Chunking

**AC-1.3.1** Happy path — logical unit chunking
WHEN a Kotlin or Java file containing multiple classes and functions is indexed
THEN the system chunks the file
SHALL produce chunks aligned to logical boundaries (class, function, or configuration block) rather than arbitrary character offsets.

**AC-1.3.2** Happy path — context preservation
WHEN a chunk is created from a source file
THEN the chunk is stored
SHALL include the file path, package declaration, and relevant imports as context within each chunk.

**AC-1.3.3** Happy path — configurable chunk size
WHEN the configuration specifies a custom chunk size (e.g., 256 tokens)
THEN the system indexes files
SHALL produce chunks whose size approximates the configured value (default ~512 tokens).

**AC-1.3.4** Edge case — very large file (>10K lines)
WHEN a file exceeds 10,000 lines
THEN the system indexes the file
SHALL chunk it by logical blocks without loading the entire file into memory, and complete without an out-of-memory error.

---

## 2. Vector Storage (FR-2)

**AC-2.1** Happy path — embedded ChromaDB
WHEN the system is started
THEN it initializes the vector database
SHALL use ChromaDB in embedded mode without requiring a separate server process.

**AC-2.2** Happy path — local storage location
WHEN the `rag index` command completes
THEN the database files are written
SHALL be stored locally inside the project directory at the configured path (e.g., `.rag/chroma_db/`).

**AC-2.3** Happy path — metadata filtering
WHEN a search query includes a metadata filter (file type, module, or language)
THEN the system executes the query
SHALL return only results matching the specified metadata filter.

**AC-2.4** Error — ChromaDB unavailable
WHEN ChromaDB is corrupted or inaccessible at query time
THEN an MCP tool is called
SHALL return an error response with a human-readable message explaining that the database is unavailable.

---

## 3. Embeddings (FR-3)

**AC-3.1** Happy path — MPS acceleration
WHEN the system runs on a Mac with Apple Silicon and MPS is available
THEN the embedding model is loaded
SHALL use the MPS device for inference.

**AC-3.2** Happy path — CPU fallback
WHEN the system runs on a machine where MPS is not available
THEN the embedding model is loaded
SHALL fall back to CPU and log a notice about the fallback.

**AC-3.3** Edge case — insufficient RAM
WHEN the system cannot allocate enough memory for the embedding model
THEN the system encounters an out-of-memory error
SHALL display a message suggesting a lighter model or reduced batch size, and exit gracefully.

---

## 4. MCP Server (FR-4)

### 4.1 Tool — `search_code`

**AC-4.1.1** Happy path
WHEN the MCP server is running and the database is populated
THEN the client calls `search_code` with a natural-language query (e.g., "network retry logic")
SHALL return a ranked list of relevant code chunks, each including file path and line number.

**AC-4.1.2** Edge case — no results
WHEN `search_code` is called with a query that matches nothing in the index
THEN the system processes the query
SHALL return an empty result set (not an error).

### 4.2 Tool — `find_class`

**AC-4.2.1** Happy path
WHEN `find_class` is called with an exact class name (e.g., "UserRepository")
THEN the system searches the index
SHALL return the chunk(s) containing that class definition with file path and line number.

**AC-4.2.2** Edge case — class not found
WHEN `find_class` is called with a name that does not exist in the index
THEN the system searches the index
SHALL return an empty result set with a message indicating the class was not found.

### 4.3 Tool — `find_function`

**AC-4.3.1** Happy path
WHEN `find_function` is called with a function name (e.g., "fetchUserProfile")
THEN the system searches the index
SHALL return chunk(s) containing that function definition with file path and line number.

### 4.4 Tool — `find_module`

**AC-4.4.1** Happy path
WHEN `find_module` is called with a module name (a directory containing `build.gradle` or `build.gradle.kts`, see C-2.15)
THEN the system queries the index
SHALL return the module's structure: list of files and their types belonging to that module.

### 4.5 Tool — `find_dependencies`

**AC-4.5.1** Happy path — file/class imports
WHEN `find_dependencies` is called with a file path or class name
THEN the system queries the index
SHALL return the list of import statements from the target file/class.

**AC-4.5.2** Happy path — module gradle dependencies
WHEN `find_dependencies` is called with a module name
THEN the system queries the index for `build.gradle[.kts]` chunks of that module
SHALL return the list of gradle dependencies declared in that module's build file.

### 4.6 Tool — `search_by_metadata`

**AC-4.6.1** Happy path
WHEN `search_by_metadata` is called with filters (e.g., file_type=".kt", module="app")
THEN the system queries the index
SHALL return all matching chunks filtered by the specified metadata fields.

### 4.7 Tool — `get_file_context`

**AC-4.7.1** Happy path
WHEN `get_file_context` is called with a file path
THEN the system queries the index
SHALL return the full indexed context of the file including surrounding code chunks, path, and line numbers.

### 4.8 MCP Server General

**AC-4.8.1** Happy path — server startup
WHEN the user starts the MCP server
THEN the server initializes
SHALL be accessible to Claude Code as a locally running MCP server.

**AC-4.8.2** Happy path — Claude Code integration
WHEN the MCP server is configured in `claude_desktop_config.json` or `.claude/settings.json`
THEN Claude Code connects to it
SHALL successfully discover and list all seven tools.

**AC-4.8.3** Happy path — response format
WHEN any MCP tool returns results
THEN the response is examined
SHALL include file path and line number for every returned chunk.

---

## 5. Automatic Incremental Update (FR-5)

### 5.1 Git Hook Trigger

**AC-5.1.1** Happy path — post-merge on develop
WHEN a `git pull` (merge) completes on the `develop` branch
THEN the `post-merge` git hook fires
SHALL automatically trigger an incremental re-indexing.

**AC-5.1.2** Edge case — merge on non-develop branch
WHEN a merge completes on a branch other than `develop`
THEN the `post-merge` git hook fires
SHALL not trigger any re-indexing.

### 5.2 Incremental Update Logic

**AC-5.2.1** Happy path — new files
WHEN the merge introduces new files of supported types
THEN incremental re-indexing runs
SHALL add chunks for all new files to the index.

**AC-5.2.2** Happy path — modified files
WHEN the merge modifies existing indexed files
THEN incremental re-indexing runs
SHALL remove old chunks for those files and add new chunks reflecting the current content.

**AC-5.2.3** Happy path — deleted files
WHEN the merge deletes files that were previously indexed
THEN incremental re-indexing runs
SHALL remove all chunks associated with the deleted files from the index.

**AC-5.2.4** Edge case — deleted module
WHEN an entire module directory is removed in the merge
THEN incremental re-indexing runs
SHALL remove all chunks belonging to that module.

**AC-5.2.5** Edge case — no file changes
WHEN a merge completes but no supported files were changed (e.g., only binary files changed)
THEN incremental re-indexing runs
SHALL complete quickly without modifying the index.

### 5.3 Manual Re-Indexing

**AC-5.3.1** Happy path — full re-index
WHEN the user runs a CLI command for full re-indexing (e.g., `rag reindex`)
THEN the system processes the entire repository
SHALL rebuild the index from scratch, replacing the previous index entirely.

**AC-5.3.2** Happy path — manual incremental update
WHEN the user runs `rag update`
THEN the system determines changed files via `git diff` (comparing against the saved last indexed commit from `.rag/last_indexed_commit`, falling back to `ORIG_HEAD` if the file does not exist)
SHALL perform an incremental update: remove stale chunks and add new ones for changed files only.

### 5.5 Commit Tracking

**AC-5.5.1** Happy path — commit saved after full index
WHEN `rag index` completes successfully
THEN the system writes the current HEAD commit hash to `.rag/last_indexed_commit`
SHALL persist the commit hash so that subsequent `rag update` calls use it as the diff base.

**AC-5.5.2** Happy path — commit saved after incremental update
WHEN `rag update` completes successfully and processes changes
THEN the system writes the current HEAD commit hash to `.rag/last_indexed_commit`
SHALL update the saved commit hash to reflect the new indexed state.

**AC-5.5.3** Happy path — commit saved after reindex
WHEN `rag reindex` completes successfully
THEN the system writes the current HEAD commit hash to `.rag/last_indexed_commit`
SHALL persist the commit hash so that subsequent `rag update` calls use it as the diff base.

**AC-5.5.4** Edge case — saved commit no longer in repository
WHEN the saved commit hash in `.rag/last_indexed_commit` references a commit that no longer exists (e.g., after force-push or garbage collection)
THEN `rag update` is run
SHALL fall back to `ORIG_HEAD`, log a warning, and continue without error.

**AC-5.5.5** Edge case — no saved commit and no ORIG_HEAD
WHEN neither `.rag/last_indexed_commit` exists nor `ORIG_HEAD` is available
THEN `rag update` is run
SHALL treat it as a no-op (no changes detected), log a warning, and suggest running `rag reindex`.

### 5.4 Concurrency

**AC-5.4.1** Edge case — parallel indexing
WHEN an indexing process is already running and a second indexing is triggered
THEN the second process attempts to start
SHALL detect the running process via file lock, skip execution, and log a warning.

---

## 6. Performance (NFR-1)

**AC-6.1** Full indexing time
WHEN a repository with 90 000+ supported files is indexed for the first time
THEN the `rag index` command completes
SHALL finish in less than 5 hours on an Apple Silicon MacBook.

**AC-6.2** Incremental update time
WHEN 10–50 files have changed in a merge
THEN incremental re-indexing runs
SHALL complete in less than 30 seconds.

**AC-6.3** Search response time
WHEN any MCP tool search is invoked
THEN the system returns results
SHALL respond in less than 3 seconds.

---

## 7. Storage & Configuration (NFR-2, NFR-3)

**AC-7.1** Gitignore
WHEN the system creates or uses the database directory
THEN the directory path is checked
SHALL be listed in `.gitignore` (or the user is instructed to add it).

**AC-7.2** Installation
WHEN a user clones the RAG project on a fresh machine
THEN they run `pip install` or `poetry install`
SHALL install all required dependencies without manual steps beyond the single install command.

**AC-7.3** Setup script
WHEN the user runs the initial setup command
THEN the system configures itself
SHALL create the database directory, install the git hook, and validate that all dependencies are available.
