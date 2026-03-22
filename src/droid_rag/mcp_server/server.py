"""MCP Server exposing 7 RAG tools for Claude Code (C-2.5, C-8.1)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from droid_rag.config import Config, load_config
from droid_rag.indexer.embedder import Embedder
from droid_rag.logging_setup import setup_logging
from droid_rag.models import Chunk
from droid_rag.storage.chroma_store import ChromaStore

logger = logging.getLogger(__name__)

# Globals loaded once at startup (C-8.4)
_config: Config | None = None
_store: ChromaStore | None = None
_embedder: Embedder | None = None


def _init_globals() -> None:
    """Initialize config, ChromaDB, and embedding model once at startup."""
    global _config, _store, _embedder
    _config = load_config()
    setup_logging(_config.log_level)
    _store = ChromaStore(_config)
    _embedder = Embedder(_config)
    logger.info("MCP server initialized: store=%s, model=%s", _config.chroma_db_path, _config.embedding_model)


def _chunks_to_response(chunks: list[Chunk]) -> list[TextContent]:
    """Format chunks as MCP TextContent with file_path and line_number (C-2.5)."""
    if not chunks:
        return [TextContent(type="text", text="No results found.")]

    results = []
    for chunk in chunks:
        result = {
            "file_path": chunk.file_path,
            "line_number": chunk.line_start,
            "line_end": chunk.line_end,
            "module": chunk.module,
            "language": chunk.language,
            "chunk_type": chunk.chunk_type,
            "content": chunk.content,
        }
        results.append(result)

    return [TextContent(type="text", text=json.dumps(results, indent=2, ensure_ascii=False))]


def create_server() -> Server:
    """Create and configure the MCP server with all 7 tools."""
    server = Server("droid-rag")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return [
            Tool(
                name="search_code",
                description="Semantic search across the indexed codebase. Returns ranked code chunks matching the natural-language query.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "Natural-language search query (e.g., 'network retry logic', 'database migration')",
                        },
                        "n_results": {
                            "type": "integer",
                            "description": "Maximum number of results to return (default: 10)",
                            "default": 10,
                        },
                        "module": {
                            "type": "string",
                            "description": "Optional: filter results to a specific Gradle module",
                        },
                    },
                    "required": ["query"],
                },
            ),
            Tool(
                name="find_class",
                description="Find a class or interface definition by exact name. Returns the chunk containing the class with file path and line number.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "class_name": {
                            "type": "string",
                            "description": "Exact class or interface name to find (e.g., 'UserRepository')",
                        },
                    },
                    "required": ["class_name"],
                },
            ),
            Tool(
                name="find_function",
                description="Find a function or method definition by name. Returns chunks containing the function with file path and line number.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "function_name": {
                            "type": "string",
                            "description": "Function or method name to find (e.g., 'fetchUserProfile')",
                        },
                    },
                    "required": ["function_name"],
                },
            ),
            Tool(
                name="find_module",
                description="Get the structure and files of a Gradle module. Returns all indexed files belonging to the specified module.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "module_name": {
                            "type": "string",
                            "description": "Gradle module name (directory containing build.gradle, e.g., 'app', 'core/network')",
                        },
                    },
                    "required": ["module_name"],
                },
            ),
            Tool(
                name="find_dependencies",
                description="Find dependencies: for a file/class — list of imports; for a module — gradle dependencies from build file.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "target": {
                            "type": "string",
                            "description": "File path, class name, or module name to find dependencies for",
                        },
                        "type": {
                            "type": "string",
                            "enum": ["imports", "gradle"],
                            "description": "'imports' for file/class imports, 'gradle' for module build dependencies",
                            "default": "imports",
                        },
                    },
                    "required": ["target"],
                },
            ),
            Tool(
                name="search_by_metadata",
                description="Search chunks by metadata filters: file_type, module, language, chunk_type.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "file_type": {
                            "type": "string",
                            "description": "Filter by file extension (e.g., '.kt', '.java', '.xml')",
                        },
                        "module": {
                            "type": "string",
                            "description": "Filter by Gradle module name",
                        },
                        "language": {
                            "type": "string",
                            "description": "Filter by language: kotlin, java, xml, gradle, yaml, markdown, text",
                        },
                        "chunk_type": {
                            "type": "string",
                            "description": "Filter by chunk type: class, function, interface, block, text",
                        },
                    },
                },
            ),
            Tool(
                name="get_file_context",
                description="Get the full indexed context of a file: all chunks with surrounding code, paths, and line numbers.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": "Project-relative file path (e.g., 'app/src/main/kotlin/com/example/UserRepository.kt')",
                        },
                    },
                    "required": ["file_path"],
                },
            ),
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[TextContent]:
        assert _store is not None
        assert _embedder is not None

        try:
            if name == "search_code":
                return _handle_search_code(arguments)
            elif name == "find_class":
                return _handle_find_class(arguments)
            elif name == "find_function":
                return _handle_find_function(arguments)
            elif name == "find_module":
                return _handle_find_module(arguments)
            elif name == "find_dependencies":
                return _handle_find_dependencies(arguments)
            elif name == "search_by_metadata":
                return _handle_search_by_metadata(arguments)
            elif name == "get_file_context":
                return _handle_get_file_context(arguments)
            else:
                return [TextContent(type="text", text=f"Unknown tool: {name}")]
        except Exception as e:
            logger.error("Tool %s failed: %s", name, e)
            return [TextContent(type="text", text=f"Error: {e}")]

    return server


def _handle_search_code(args: dict) -> list[TextContent]:
    """Semantic search (AC-4.1.1, AC-4.1.2)."""
    query = args["query"]
    n_results = args.get("n_results", 10)
    module = args.get("module")

    query_embedding = _embedder.embed_single(query)
    where = {"module": module} if module else None
    chunks = _store.query_semantic(query_embedding, n_results=n_results, where=where)
    return _chunks_to_response(chunks)


def _handle_find_class(args: dict) -> list[TextContent]:
    """Find class by name (AC-4.2.1, AC-4.2.2)."""
    class_name = args["class_name"]

    # Search in class_names metadata (comma-separated)
    all_chunks = _store.query_by_metadata(
        {"chunk_type": "class"}, limit=500
    )
    matches = [c for c in all_chunks if class_name in c.class_names]

    if not matches:
        # Try semantic search as fallback
        query_embedding = _embedder.embed_single(f"class {class_name}")
        matches = _store.query_semantic(query_embedding, n_results=5)
        matches = [c for c in matches if class_name in c.content]

    return _chunks_to_response(matches)


def _handle_find_function(args: dict) -> list[TextContent]:
    """Find function by name (AC-4.3.1)."""
    function_name = args["function_name"]

    all_chunks = _store.query_by_metadata(
        {"chunk_type": "function"}, limit=500
    )
    matches = [c for c in all_chunks if function_name in c.function_names]

    if not matches:
        # Also check class chunks that may contain the function
        class_chunks = _store.query_by_metadata(
            {"chunk_type": "class"}, limit=500
        )
        matches = [c for c in class_chunks if function_name in c.function_names]

    if not matches:
        # Semantic fallback
        query_embedding = _embedder.embed_single(f"function {function_name}")
        matches = _store.query_semantic(query_embedding, n_results=5)
        matches = [c for c in matches if function_name in c.content]

    return _chunks_to_response(matches)


def _handle_find_module(args: dict) -> list[TextContent]:
    """Find module structure (AC-4.4.1)."""
    module_name = args["module_name"]
    chunks = _store.query_by_metadata({"module": module_name}, limit=500)

    if not chunks:
        return _chunks_to_response([])

    # Group by file for structure view
    files: dict[str, list[str]] = {}
    for c in chunks:
        if c.file_path not in files:
            files[c.file_path] = []
        files[c.file_path].append(c.file_type)

    structure = {
        "module": module_name,
        "file_count": len(files),
        "files": [
            {"file_path": fp, "file_type": types[0] if types else ""}
            for fp, types in sorted(files.items())
        ],
    }
    return [TextContent(type="text", text=json.dumps(structure, indent=2, ensure_ascii=False))]


def _handle_find_dependencies(args: dict) -> list[TextContent]:
    """Find dependencies (AC-4.5.1, AC-4.5.2)."""
    target = args["target"]
    dep_type = args.get("type", "imports")

    if dep_type == "gradle":
        # Find build.gradle chunks for the module
        chunks = _store.query_by_metadata({"module": target}, limit=100)
        gradle_chunks = [c for c in chunks if c.language == "gradle"]
        return _chunks_to_response(gradle_chunks)
    else:
        # Find imports for a file or class
        # Try as file path first
        chunks = _store.query_by_metadata({"file_path": target}, limit=100)
        if not chunks:
            # Try as class name
            all_chunks = _store.query_by_metadata({"chunk_type": "class"}, limit=500)
            chunks = [c for c in all_chunks if target in c.class_names]

        if not chunks:
            return _chunks_to_response([])

        # Collect unique imports
        all_imports: list[str] = []
        seen: set[str] = set()
        for c in chunks:
            for imp in c.imports:
                if imp not in seen:
                    all_imports.append(imp)
                    seen.add(imp)

        result = {
            "target": target,
            "imports": all_imports,
            "source_files": list({c.file_path for c in chunks}),
        }
        return [TextContent(type="text", text=json.dumps(result, indent=2, ensure_ascii=False))]


def _handle_search_by_metadata(args: dict) -> list[TextContent]:
    """Search by metadata filters (AC-4.6.1)."""
    where: dict[str, str] = {}
    for key in ("file_type", "module", "language", "chunk_type"):
        if key in args and args[key]:
            where[key] = args[key]

    if not where:
        return [TextContent(type="text", text="No filters provided. Specify at least one: file_type, module, language, chunk_type.")]

    chunks = _store.query_by_metadata(where, limit=50)
    return _chunks_to_response(chunks)


def _handle_get_file_context(args: dict) -> list[TextContent]:
    """Get full file context (AC-4.7.1)."""
    file_path = args["file_path"]
    chunks = _store.query_by_metadata({"file_path": file_path}, limit=100)

    if not chunks:
        return _chunks_to_response([])

    # Sort by line number
    chunks.sort(key=lambda c: c.line_start)
    return _chunks_to_response(chunks)


async def run_server() -> None:
    """Start the MCP server via stdio transport (C-8.1)."""
    _init_globals()
    server = create_server()

    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def main() -> None:
    """Entry point for python -m droid_rag.mcp_server.server."""
    import asyncio
    asyncio.run(run_server())


if __name__ == "__main__":
    main()
