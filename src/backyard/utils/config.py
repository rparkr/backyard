"""Environment variable configuration for backyard sandbox.

All key configuration parameters can be set via environment variables with
the `BACKYARD_` prefix, providing a way to configure sandboxes without
modifying code.

Example:
    >>> from backyard.utils.config import env_int, env_bool
    >>> max_memory = env_int("MAX_MEMORY_MB", 128)
    >>> readonly = env_bool("READONLY", False)
"""

from __future__ import annotations

import os
from typing import TypeVar

T = TypeVar("T")

PREFIX = "BACKYARD_"


def env_str(name: str, default: str) -> str:
    """Read a `BACKYARD_<name>` env var as a string.

    Args:
        name: Suffix after `BACKYARD_` (e.g. `"IMAGE_NAME"`).
        default: Value returned if the env var is not set.

    Returns:
        The env var value, or *default*.
    """
    return os.environ.get(f"{PREFIX}{name}", default)


def env_int(name: str, default: int) -> int:
    """Read a `BACKYARD_<name>` env var as an integer.

    Args:
        name: Suffix after `BACKYARD_`.
        default: Value returned if the env var is not set or unparseable.

    Returns:
        The parsed integer, or *default*.
    """
    val = os.environ.get(f"{PREFIX}{name}")
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def env_float(name: str, default: float) -> float:
    """Read a `BACKYARD_<name>` env var as a float.

    Args:
        name: Suffix after `BACKYARD_`.
        default: Value returned if the env var is not set or unparseable.

    Returns:
        The parsed float, or *default*.
    """
    val = os.environ.get(f"{PREFIX}{name}")
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def env_str_enum(name: str, default: str, valid_values: frozenset[str]) -> str:
    """Read a `BACKYARD_<name>` env var as one of a set of valid string values.

    Args:
        name: Suffix after `BACKYARD_`.
        default: Value returned if the env var is not set or invalid.
        valid_values: Set of acceptable values.

    Returns:
        The env var value if valid, otherwise *default*.
    """
    val = os.environ.get(f"{PREFIX}{name}")
    if val is None or val.strip().lower() not in valid_values:
        return default
    return val.strip().lower()


def env_bool(name: str, default: bool) -> bool:
    """Read a `BACKYARD_<name>` env var as a boolean.

    Accepted truthy values (case-insensitive): `"1"`, `"true"`, `"yes"`.
    All other non-empty values are `False`. Unset returns *default*.

    Args:
        name: Suffix after `BACKYARD_`.
        default: Value returned if the env var is not set.

    Returns:
        The parsed boolean, or *default*.
    """
    val = os.environ.get(f"{PREFIX}{name}")
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes"}
