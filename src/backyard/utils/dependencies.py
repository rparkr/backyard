"""Python dependency detection and module-to-PyPI package name mapping.

Provides:
  - Python dependency detection from AST analysis
  - Module-to-PyPI package name mapping loading (with in-memory caching)
  - Standard library module set for filtering
"""

from __future__ import annotations

import ast
import datetime
import json
import sys
import time
from importlib.resources import files
from typing import Any

from backyard.utils import get_logger
from backyard.utils.fetch_mapping import fetch_mapping

logger = get_logger(__name__)

# In-memory cache for the module mapping to avoid file I/O on every access.
# Re-reads from disk at most once per hour (or when the file is >1 week stale).
_MODULE_MAPPING_CACHE: dict[str, Any] | None = None
_MODULE_MAPPING_CACHE_TIME: float = 0.0
_MODULE_MAPPING_CACHE_TTL: float = 3600.0  # 1 hour


def _clear_module_mapping_cache() -> None:
    """Clear the in-memory module mapping cache (exposed for testing)."""
    global _MODULE_MAPPING_CACHE, _MODULE_MAPPING_CACHE_TIME
    _MODULE_MAPPING_CACHE = None
    _MODULE_MAPPING_CACHE_TIME = 0.0


# Standard library modules for PEP 723 metadata filtering and dependency detection
STD_LIB: frozenset[str] = getattr(
    sys,
    "stdlib_module_names",
    frozenset(
        [
            "abc",
            "argparse",
            "ast",
            "asyncio",
            "base64",
            "collections",
            "contextlib",
            "copy",
            "csv",
            "datetime",
            "decimal",
            "enum",
            "functools",
            "glob",
            "hashlib",
            "html",
            "http",
            "importlib",
            "inspect",
            "io",
            "itertools",
            "json",
            "logging",
            "math",
            "multiprocessing",
            "os",
            "pathlib",
            "pickle",
            "pprint",
            "queue",
            "random",
            "re",
            "shutil",
            "signal",
            "socket",
            "sqlite3",
            "statistics",
            "string",
            "struct",
            "subprocess",
            "sys",
            "tempfile",
            "threading",
            "time",
            "traceback",
            "types",
            "typing",
            "unittest",
            "urllib",
            "uuid",
            "warnings",
            "xml",
            "zipfile",
        ]
    ),
)


def load_module_mapping() -> dict[str, str]:
    """Load the module-to-PyPI package name mapping (cached in memory).

    Reads `module_mapping.json` from the package data directory. The
    result is cached in memory for `_MODULE_MAPPING_CACHE_TTL` seconds
    (default 1 hour) to avoid repeated file I/O on every `run_async` call.

    If the cached data on disk is more than 1 week stale, an updated
    mapping is fetched from the marimo project's GitHub repository.

    Returns:
        dict mapping module import names (`"numpy"`) to PyPI package
        names (`"numpy"`). Returns an empty dict if the mapping cannot
        be loaded.
    """
    global _MODULE_MAPPING_CACHE, _MODULE_MAPPING_CACHE_TIME

    now = time.time()
    if (
        _MODULE_MAPPING_CACHE is not None
        and (now - _MODULE_MAPPING_CACHE_TIME) < _MODULE_MAPPING_CACHE_TTL
    ):
        return _MODULE_MAPPING_CACHE

    mapping_file = files("backyard.utils").joinpath("module_mapping.json")

    try:
        with mapping_file.open("r") as f:
            data = json.load(f)
            fetch_time = datetime.datetime.fromisoformat(
                data["_metadata"]["date_fetched"]
            )
            if (
                datetime.datetime.now(datetime.timezone.utc) - fetch_time
            ) > datetime.timedelta(weeks=1):
                mapping = fetch_mapping(return_mapping=True)
                if mapping:
                    _MODULE_MAPPING_CACHE = mapping
                    _MODULE_MAPPING_CACHE_TIME = now
                    return mapping
            mapping = data.get("mapping", {})
            _MODULE_MAPPING_CACHE = mapping
            _MODULE_MAPPING_CACHE_TIME = now
            return mapping
    except Exception as e:
        logger.warning(
            f"Failed to load module mapping from {mapping_file}: {e}", exc_info=True
        )
        # Return stale cache if available, otherwise empty
        if _MODULE_MAPPING_CACHE is not None:
            return _MODULE_MAPPING_CACHE
    return {}


def detect_dependencies(
    code: str,
    module_mapping: dict[str, str],
    ast_tree: ast.Module | None = None,
) -> list[str]:
    """Detect PyPI dependencies from Python source code.

    Parses the code into an AST, extracts all import statements, filters
    out standard library modules, and maps remaining module names to their
    PyPI package names using the provided mapping.

    If an `ast_tree` is provided (e.g. from a previous call to
    `ast.parse`), it is used directly to avoid re-parsing the code.

    Args:
        code: Python source code to analyze.
        module_mapping: Mapping from module import names to PyPI package
            names (e.g. from `load_module_mapping`).
        ast_tree: Pre-parsed AST. If not provided, the code is parsed.

    Returns:
        Sorted list of PyPI package names that the code depends on.
        Returns an empty list if the code cannot be parsed.
    """
    if ast_tree is None:
        try:
            ast_tree = ast.parse(code)
        except SyntaxError:
            return []

    imports: set[str] = set()
    for node in ast.walk(ast_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module.split(".")[0])

    dependencies = set()
    for imp in imports:
        if imp in STD_LIB:
            continue
        pypi_name = module_mapping.get(imp, imp)
        dependencies.add(pypi_name)

    return sorted(list(dependencies))
