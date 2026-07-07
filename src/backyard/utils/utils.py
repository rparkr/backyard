import datetime
import ast
import json
import subprocess
import sys
from importlib.resources import files

from backyard.utils import get_logger

# Import separately; avoiding circular reference
from backyard.utils.fetch_mapping import fetch_mapping

logger = get_logger(__name__)

# Standard library modules for PEP 723 metadata filtering and dependency detection
STD_LIB = getattr(
    sys,
    "stdlib_module_names",
    frozenset([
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
    ]),
)


def load_module_mapping() -> dict[str, str]:
    """Load the module-to-PyPI package name mapping."""
    # Use importlib.resources.files to access the mapping file, which works even when
    # this package is installed (i.e., it is more robust than pathlib.Path).
    mapping_file = files("backyard").joinpath("module_mapping.json")

    try:
        with mapping_file.open("r") as f:
            data = json.load(f)
            # Refresh if the cached data is more than 1 week old
            now = datetime.datetime.now(datetime.timezone.utc)
            if (
                now - datetime.datetime.fromisoformat(data["_metadata"]["date_fetched"])
            ) > datetime.timedelta(weeks=1):
                mapping = fetch_mapping(return_dict=True)
                return mapping or {}
            return data.get("mapping", {})
    except Exception as e:
        logger.warning(
            f"Failed to load module mapping from {mapping_file}: {e}", exc_info=True
        )
    return {}


def detect_dependencies(code: str, module_mapping: dict[str, str]) -> list[str]:
    """Detect PyPI dependencies from Python code."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []

    imports: set[str] = set()
    for node in ast.walk(tree):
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


def detect_container_runtime() -> str:
    """Detect the container runtime (podman or docker) available on the system.

    Attempts to detect podman first, then falls back to docker if podman is not
    available. This ensures podman is prioritized when both are installed.

    Returns:
        str: Either "podman" or "docker" depending on what's available.

    Raises:
        RuntimeError: If neither podman nor docker is available.
    """
    # Try podman first
    try:
        result = subprocess.run(
            ["podman", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            logger.info("Detected container runtime: podman")
            return "podman"
    except FileNotFoundError:
        logger.debug("Podman not found, falling back to docker")

    # Fall back to docker
    try:
        result = subprocess.run(
            ["docker", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            logger.info("Detected container runtime: docker")
            return "docker"
    except FileNotFoundError:
        logger.error("Neither podman nor docker found")

    raise RuntimeError(
        "No container runtime (podman nor docker) found. "
        "Please install either podman or docker."
    )
