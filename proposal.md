# Proposal: Local RAG System for Large Android Mono-Repository

## Problem

AI coding agents (such as Claude Code) have a limited context window and no persistent knowledge of a project's codebase. When working with a large Android mono-repository (100,000+ files, hundreds of Gradle modules), the agent cannot:

- Find relevant code without explicit file paths from the developer
- Understand cross-module dependencies or project structure
- Discover where a specific class, interface, or function is defined
- Reason about build configuration, CI/CD pipelines, or ProGuard rules

This forces developers into a manual "point the agent to the right file" workflow, which negates much of the productivity benefit of AI-assisted coding.

## Proposed Solution

Build a **local Retrieval-Augmented Generation (RAG)** system that:

1. **Indexes the entire codebase** into a vector database (ChromaDB), using code-aware chunking (tree-sitter AST parsing for Kotlin/Java) to preserve semantic boundaries (classes, functions, interfaces)
2. **Generates embeddings** locally via sentence-transformers, with MPS hardware acceleration on Apple Silicon
3. **Exposes 7 search tools** to Claude Code through the MCP (Model Context Protocol) server — enabling semantic search, structural queries, dependency lookups, and metadata filtering
4. **Keeps the index in sync** automatically via a post-merge git hook that performs incremental updates (only re-indexes changed files, tracked by saved commit hash)

## Why RAG, Not Fine-Tuning or Full Context?

| Approach | Limitation |
|---|---|
| Paste full codebase into context | Physically impossible for 90K+ files; context windows are 100K-200K tokens |
| Fine-tune a model on the codebase | Expensive, slow, requires retraining on every change, loses recency |
| RAG (this approach) | Only retrieves the ~10 most relevant chunks per query; index updates in seconds; no model retraining needed |

## Architecture Overview

```
┌─────────────────┐     stdio/MCP      ┌──────────────────┐
│   Claude Code   │◄──────────────────►│   MCP Server     │
│   (AI Agent)    │    7 search tools   │   (droid_rag)    │
└─────────────────┘                     └────────┬─────────┘
                                                 │
                                    ┌────────────┼────────────┐
                                    │            │            │
                              ┌─────▼─────┐ ┌───▼───┐ ┌──────▼──────┐
                              │  Embedder  │ │ChromaDB│ │  Indexer    │
                              │ (sentence- │ │(vector │ │ (parser +   │
                              │ transformers)│ │  DB)  │ │  chunker)  │
                              └───────────┘ └───────┘ └─────────────┘
                                    ▲                        │
                                    │    ┌───────────────────┘
                                    │    │
                              ┌─────▼────▼──┐
                              │  Android     │
                              │  Mono-Repo   │
                              │  (90K+ files)│
                              └──────────────┘
```

## Key Technical Decisions

- **ChromaDB (embedded mode)** — no server process, data stored locally in `.rag/chroma_db/`, zero infrastructure overhead
- **tree-sitter for AST-based chunking** — splits Kotlin/Java files at class and function boundaries instead of arbitrary character offsets, preserving semantic context in each chunk
- **MPS acceleration** — uses Apple Silicon GPU for embedding generation; falls back to CPU transparently
- **Incremental updates via saved commit hash** — after each indexing operation, the HEAD commit SHA is persisted to `.rag/last_indexed_commit`; subsequent `rag update` calls diff only from that point, making updates fast (~30s for 10-50 files)
- **MCP protocol (stdio transport)** — native integration with Claude Code; no HTTP server, no ports, no authentication

## Scope

**In scope:**
- Full and incremental indexing of Kotlin, Java, XML, Gradle, YAML, Markdown, and config files
- 7 MCP tools: semantic search, class/function/module/dependency lookup, metadata filtering, file context
- CLI with 6 commands: `index`, `reindex`, `update`, `status`, `setup`, `serve`
- Post-merge git hook for automatic index updates on `develop` branch
- Concurrency protection via file lock

**Out of scope:**
- Cloud deployment or multi-user access
- Git history indexing (commits, PRs, blame)
- Web UI
- Embedding model fine-tuning
- Support for multiple repositories

## Expected Impact

- Claude Code can find any class, function, or module in the 90K-file codebase in < 3 seconds
- Developers no longer need to manually locate and paste code context
- The index stays current automatically after every `git pull`
- Entire system runs locally with zero cloud dependencies
