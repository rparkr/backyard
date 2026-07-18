"""Utility modules for the backyard sandbox.

Provides helpers for:
  - Structured JSON logging (`backyard.utils.logging`)
  - Container runtime detection and gVisor checks (`backyard.utils.runtime`)
  - File operations, gitignore parsing, change tracking (`backyard.utils.files`)
  - Async event loop management (`backyard.utils.async_utils`)
  - Module-to-PyPI package name mapping (`backyard.utils.dependencies`)
  - Mapping data fetching (`backyard.utils.fetch_mapping`)
  - Environment variable configuration (`backyard.utils.config`)
"""

from backyard.utils.logging import get_logger

from backyard.utils.async_utils import get_background_loop, run_sync
from backyard.utils.config import env_bool, env_float, env_int, env_str
from backyard.utils.dependencies import (
    STD_LIB,
    detect_dependencies,
    load_module_mapping,
)
from backyard.utils.files import (
    ALWAYS_IGNORED,
    FileChangesTracker,
    GitIgnorePattern,
    get_directory_snapshot,
    get_file_changes,
    is_binary,
    is_readonly_error,
    parse_gitignore,
    split_workspace_paths,
)
from backyard.utils.runtime import check_gvisor_available, detect_container_runtime

__all__ = [
    "ALWAYS_IGNORED",
    "STD_LIB",
    "FileChangesTracker",
    "GitIgnorePattern",
    "env_bool",
    "env_float",
    "env_int",
    "env_str",
    "get_background_loop",
    "check_gvisor_available",
    "detect_container_runtime",
    "detect_dependencies",
    "get_directory_snapshot",
    "get_file_changes",
    "is_binary",
    "is_readonly_error",
    "load_module_mapping",
    "parse_gitignore",
    "run_sync",
    "split_workspace_paths",
    "get_logger",
]
