"""
Update the mapping of module import name to PyPI package name.

Uses the `module_name_to_pypi_name()` function from the marimo package to generate
the mapping. See https://github.com/marimo-team/marimo/blob/main/marimo/_runtime/packages/module_name_to_pypi_name.py

Usage:
    $ python -m backyard.utils.fetch_mapping

This function runs automatically when the Docker sandbox is used and the cached
mapping is more than 1 week old.
"""

import datetime
import json
import urllib.request
from importlib.resources import as_file, files
from urllib.error import URLError

from backyard.utils import get_logger

logger = get_logger(__name__)

URL = "https://raw.githubusercontent.com/marimo-team/marimo/refs/heads/main/marimo/_runtime/packages/module_name_to_pypi_name.py"
# Use importlib.resources.files to access the mapping file, which works even when
# this package is installed (i.e., it is more robust than pathlib.Path).
mapping_file = files("backyard").joinpath("module_mapping.json")


def fetch_mapping(return_dict: bool = False) -> dict[str, str] | None:
    """Fetch the mapping of module import names to PyPI package names.

    Args:
        return_dict: Whether to return the mapping as a dict.

    Returns:
        dict: The mapping of module import names to PyPI package names.
    """
    # Lazy-load to avoid circular import
    from backyard import Sandbox

    logger.info(
        "Updating mapping of module import names to PyPI package names", source=URL
    )
    try:
        with urllib.request.urlopen(URL) as response:
            content = response.read().decode("utf-8")
    except URLError as e:
        logger.error(f"Error fetching mapping from {URL}: {e}", exc_info=True)
        return

    # Skip to the function definition since Monty does not support
    # `from __futures__ import annotation`
    start_idx = content.find("def")
    if start_idx == -1:
        logger.error("Could not find function definition in mapping script")
        return

    code = content[start_idx:] + "\n\nmodule_name_to_pypi_name()"

    res = Sandbox().run(code)
    if res.failed or not res.result:
        logger.error(f"Error running mapping script: {res.errors}")
        return

    mapping = res.result

    # Add metadata
    data = {
        "_metadata": {
            "source": "https://github.com/marimo-team/marimo/blob/main/marimo/_runtime/packages/module_name_to_pypi_name.py",
            "description": "Mapping from Python module names to PyPI package names, sourced from marimo.",
            "date_fetched": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
        "mapping": mapping,
    }

    with as_file(mapping_file) as f:
        f.write_text(json.dumps(data, indent=4))

    logger.info(f"Successfully saved mapping to {mapping_file}")

    if return_dict:
        return mapping
    return None


if __name__ == "__main__":
    fetch_mapping()
