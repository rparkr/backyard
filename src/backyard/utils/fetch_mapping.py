"""
Update the mapping of module import name to PyPI package name.

Downloads a static mapping from the marimo project and extracts the dict
literal from the source by parsing it with `ast` (no execution). See
https://github.com/marimo-team/marimo/blob/main/marimo/_runtime/packages/module_name_to_pypi_name.py

Usage:
    $ python -m backyard.utils.fetch_mapping

The mapping is optional: it only improves dependency-name accuracy when an
import name differs from its PyPI package name (e.g. `sklearn` ->
`scikit-learn`). When the cached mapping is missing or stale, sandboxes fall
back to using the import name directly. Refreshes are opt-in via the
`BACKYARD_REFRESH_MODULE_MAPPING` environment variable and, when enabled,
run in a background thread so they never block code execution.
"""

import ast
import datetime
import json
import urllib.request
from importlib.resources import as_file, files
from urllib.error import URLError

from backyard.utils import get_logger

logger = get_logger(__name__)

URL = "https://raw.githubusercontent.com/marimo-team/marimo/refs/heads/main/marimo/_runtime/packages/module_name_to_pypi_name.py"
FETCH_TIMEOUT_SECONDS = 30
# Use importlib.resources.files to access the mapping file, which works even when
# this package is installed (i.e., it is more robust than pathlib.Path).
mapping_file = files("backyard.utils").joinpath("module_mapping.json")


def _find_mapping_node(tree: ast.AST) -> ast.expr | None:
    """Locate the dictionary expression returned by `module_name_to_pypi_name()`.

    Args:
        tree: The parsed AST of the downloaded source.

    Returns:
        The returned expression node, or `None` if no suitable mapping can be
        found.
    """
    # Prefer the return statement inside the expected function.
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.FunctionDef)
            and node.name == "module_name_to_pypi_name"
        ):
            for child in ast.walk(node):
                if isinstance(child, ast.Return) and child.value is not None:
                    return child.value

    # Fall back to the first dict literal returned anywhere in the module.
    for node in ast.walk(tree):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            return node.value
    return None


def parse_mapping_source(content: str) -> dict[str, str]:
    """Extract the module-to-PyPI mapping from marimo's source without executing it.

    Parses the source into an AST, finds the dictionary literal returned by
    `module_name_to_pypi_name()`, and decodes it with `ast.literal_eval`.
    Neither `ast.parse` nor `ast.literal_eval` executes code, and
    `ast.literal_eval` only accepts Python literals, so nothing from the
    downloaded file is ever run.

    Args:
        content: The downloaded Python source containing
            `module_name_to_pypi_name()`.

    Returns:
        The mapping of module import names to PyPI package names.

    Raises:
        ValueError: If the source cannot be parsed, the mapping literal cannot
            be located, or it is not a dictionary of strings.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError as exc:
        raise ValueError(f"Could not parse module mapping source: {exc}") from exc

    mapping_node = _find_mapping_node(tree)
    if mapping_node is None:
        raise ValueError(
            "Could not locate the module_name_to_pypi_name() mapping literal"
        )
    try:
        parsed = ast.literal_eval(mapping_node)
    except (ValueError, SyntaxError) as exc:
        raise ValueError(f"Could not parse module mapping literal: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Parsed module mapping is not a dictionary")
    return {str(key): str(value) for key, value in parsed.items()}


def fetch_mapping(return_mapping: bool = False) -> dict[str, str] | None:
    """Fetch the mapping of module import names to PyPI package names.

    Downloads the mapping script from marimo's GitHub repository, statically
    parses the module-to-PyPI dictionary it contains, and saves the result to
    `module_mapping.json`. The downloaded code is never executed.

    Args:
        return_mapping: If True, return the mapping dict to the caller.

    Returns:
        The mapping of module import names to PyPI package names, or None
        if `return_mapping` is False or the fetch failed.
    """
    logger.info(
        "Updating mapping of module import names to PyPI package names",
        extra={"source": URL},
    )
    try:
        with urllib.request.urlopen(URL, timeout=FETCH_TIMEOUT_SECONDS) as response:
            content = response.read().decode("utf-8")
        mapping = parse_mapping_source(content)
    except (URLError, OSError, ValueError) as exc:
        logger.error(f"Error fetching mapping from {URL}: {exc}", exc_info=True)
        return None

    # Add metadata
    data = {
        "_metadata": {
            "source": "https://github.com/marimo-team/marimo/blob/main/marimo/_runtime/packages/module_name_to_pypi_name.py",
            "description": "Mapping from Python module names to PyPI package names, sourced from marimo.",
            "date_fetched": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
        "mapping": mapping,
    }

    try:
        with as_file(mapping_file) as path:
            path.write_text(json.dumps(data, indent=4))
    except OSError as exc:
        logger.error(f"Failed to write mapping to {mapping_file}: {exc}", exc_info=True)
    else:
        logger.info(f"Successfully saved mapping to {mapping_file}")

    if return_mapping:
        return mapping
    return None


if __name__ == "__main__":
    fetch_mapping()
