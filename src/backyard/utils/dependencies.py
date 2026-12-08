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
import threading
import time
from importlib.resources import files
from typing import Any

from backyard.utils import get_logger
from backyard.utils.config import env_bool
from backyard.utils.fetch_mapping import fetch_mapping

logger = get_logger(__name__)

# In-memory cache for the module mapping to avoid file I/O on every access.
# Re-reads from disk at most once per hour.
_MODULE_MAPPING_CACHE: dict[str, Any] | None = None
_MODULE_MAPPING_CACHE_TIME: float = 0.0
_MODULE_MAPPING_CACHE_TTL: float = 3600.0  # 1 hour

# A cached mapping older than this is considered stale. Refreshing stale data
# is an optional, best-effort enhancement: it is opt-in via the
# `BACKYARD_REFRESH_MODULE_MAPPING` env var and always happens in the
# background so it can never block code execution.
_MAPPING_STALE_AFTER: datetime.timedelta = datetime.timedelta(weeks=1)
_MAPPING_REFRESH_LOCK = threading.Lock()
_MAPPING_REFRESH_IN_FLIGHT: bool = False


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


def _read_mapping_file() -> tuple[dict[str, str], datetime.datetime | None]:
    """Read the cached mapping and its fetch time from package data.

    Returns:
        A tuple of `(mapping, fetch_time)`. `fetch_time` is `None` when the
        metadata is missing or cannot be parsed.

    Raises:
        OSError: If the mapping file cannot be read.
        json.JSONDecodeError: If the mapping file is not valid JSON.
    """
    mapping_file = files("backyard.utils").joinpath("module_mapping.json")
    with mapping_file.open("r") as f:
        data = json.load(f)

    raw_fetch_time = data.get("_metadata", {}).get("date_fetched")
    fetch_time: datetime.datetime | None = None
    if isinstance(raw_fetch_time, str):
        try:
            fetch_time = datetime.datetime.fromisoformat(raw_fetch_time)
        except ValueError:
            fetch_time = None
    if fetch_time is not None and fetch_time.tzinfo is None:
        fetch_time = fetch_time.replace(tzinfo=datetime.timezone.utc)

    mapping = data.get("mapping", {})
    if not isinstance(mapping, dict):
        mapping = {}
    return mapping, fetch_time


def _run_mapping_refresh() -> None:
    """Fetch an updated mapping and cache it (runs in a background thread).

    This is best-effort: any failure is logged and ignored because a stale or
    missing mapping only reduces dependency-name accuracy and must never
    interfere with execution.
    """
    global _MAPPING_REFRESH_IN_FLIGHT
    global _MODULE_MAPPING_CACHE, _MODULE_MAPPING_CACHE_TIME

    try:
        mapping = fetch_mapping(return_mapping=True)
        if mapping:
            _MODULE_MAPPING_CACHE = mapping
            _MODULE_MAPPING_CACHE_TIME = time.time()
    except Exception:  # noqa: BLE001 - background work must never crash
        logger.warning("Background module mapping refresh failed", exc_info=True)
    finally:
        with _MAPPING_REFRESH_LOCK:
            _MAPPING_REFRESH_IN_FLIGHT = False


def _refresh_mapping_in_background() -> None:
    """Start a background refresh of the mapping, at most one at a time.

    Returns immediately so callers never block on network I/O. If a refresh is
    already running this is a no-op.
    """
    global _MAPPING_REFRESH_IN_FLIGHT
    with _MAPPING_REFRESH_LOCK:
        if _MAPPING_REFRESH_IN_FLIGHT:
            return
        _MAPPING_REFRESH_IN_FLIGHT = True

    threading.Thread(
        target=_run_mapping_refresh,
        name="module-mapping-refresh",
        daemon=True,
    ).start()


def load_module_mapping() -> dict[str, str]:
    """Load the module-to-PyPI package name mapping (cached in memory).

    Reads `module_mapping.json` from the package data directory. The result is
    cached in memory for `_MODULE_MAPPING_CACHE_TTL` seconds (default 1 hour)
    to avoid repeated file I/O on every `run_async` call.

    This function never blocks on the network. If the cached data on disk is
    stale and background refreshes are enabled via the
    `BACKYARD_REFRESH_MODULE_MAPPING` environment variable, a refresh is
    started in a background thread while the currently cached (possibly stale)
    mapping is returned immediately.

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

    try:
        mapping, fetch_time = _read_mapping_file()
    except Exception as e:
        logger.warning(
            f"Failed to load module mapping from package data: {e}", exc_info=True
        )
        # Return stale cache if available, otherwise empty
        if _MODULE_MAPPING_CACHE is not None:
            return _MODULE_MAPPING_CACHE
        return {}

    _MODULE_MAPPING_CACHE = mapping
    _MODULE_MAPPING_CACHE_TIME = now

    if (
        fetch_time is not None
        and (datetime.datetime.now(datetime.timezone.utc) - fetch_time)
        > _MAPPING_STALE_AFTER
        and env_bool("REFRESH_MODULE_MAPPING", False)
    ):
        logger.info(
            "Module mapping is stale; refreshing in the background",
            extra={"date_fetched": fetch_time.isoformat()},
        )
        _refresh_mapping_in_background()

    return mapping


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
