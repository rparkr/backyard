"""Structured JSON logging for the backyard sandbox.

Sets up a root logger with two handlers:
  - File handler: writes DEBUG-level JSON logs to logs/log_<timestamp>.jsonl
  - Stream handler: writes WARNING-level JSON logs to stderr

Project-level loggers (`backyard`, `__main__`) are set to DEBUG level;
third-party library logs default to WARNING.

The log directory can be configured via the `BACKYARD_LOG_DIR` environment
variable; defaults to `logs` (relative to the current working directory).

Usage:
    >>> from backyard.utils import get_logger
    >>> logger = get_logger(__name__)
    >>> logger.info("Container started", extra={"container_id": "abc"})
"""

import datetime
import json
import logging
import time
from pathlib import Path

from backyard.utils.config import env_str


class JSONFormatter(logging.Formatter):
    """Format log records as single-line JSON objects.

    Each log entry includes timestamp, level, path, function, line, message,
    and any extra attributes passed via the `extra` keyword. Exception and
    stack info are included when present.

    Attributes:
        COMMON_ATTRS: Set of standard LogRecord attribute names that are
            excluded from the JSON output's extra fields.
    """

    COMMON_ATTRS = {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
        "message",
    }

    def format(self, record):
        """Format a log record as a JSON string.

        Args:
            record: A `logging.LogRecord` instance.

        Returns:
            str: JSON-encoded log entry with timestamp, level, location,
            message, and any extra attributes.
        """
        log_entry = {
            "timestamp": self.formatTime(record, datefmt="%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "path": record.pathname,
            "function": record.funcName,
            "line": record.lineno,
            "message": record.getMessage(),
        }
        # Dynamically add "extra" attributes (items in record.__dict__ but not in COMMON_ATTRS)
        for key, value in record.__dict__.items():
            if key not in self.COMMON_ATTRS:
                log_entry[key] = value

        # Handle exceptions and stack traces
        if record.exc_info:
            log_entry["exc_info"] = self.formatException(record.exc_info)
        if record.stack_info:
            log_entry["stack_info"] = self.formatStack(record.stack_info)

        return json.dumps(log_entry)

    def formatTime(self, record, datefmt=None):
        """Format the creation time of a log record as a UTC ISO-8601 string.

        Args:
            record: A `logging.LogRecord` instance.
            datefmt: A strftime-compatible format string. If `None`, defaults
                to `%Y-%m-%dT%H:%M:%SZ`.

        Returns:
            str: The formatted timestamp.
        """
        return time.strftime(
            datefmt or "%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)
        )


def _setup_logging():
    """Configure the root logger with JSON file and stderr handlers.

    Creates a `logs/` directory in the current working directory, then
    attaches a file handler (DEBUG level, JSON) and a stderr stream handler
    (WARNING level, JSON). Project loggers are set to DEBUG; third-party
    libraries remain at WARNING.

    Returns:
        logging.Logger: The configured root logger.
    """
    log_dir = Path(env_str("LOG_DIR", "logs"))
    log_dir.mkdir(parents=True, exist_ok=True)
    file_name = log_dir / (
        "log_"
        + datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
        + ".jsonl"
    )

    logger = logging.getLogger()
    file_handler = logging.FileHandler(file_name, mode="w", delay=True)
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(JSONFormatter())

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(logging.WARNING)
    stream_handler.setFormatter(JSONFormatter())

    logger.addHandler(stream_handler)
    logger.addHandler(file_handler)
    # Set the root logger to WARNING to suppress most third-party library logs
    logger.setLevel(logging.WARNING)

    # Allow overriding log levels via env var, e.g. BACKYARD_LOG_LEVEL=INFO.
    # File handler gets the more verbose level; stderr handler gets the less verbose one.
    log_level = env_str("LOG_LEVEL", "DEBUG").upper()
    valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
    if log_level not in valid_levels:
        log_level = "DEBUG"

    # Explicitly set project loggers
    logging.getLogger("backyard").setLevel(log_level)
    logging.getLogger("__main__").setLevel(log_level)

    return logger


logger = _setup_logging()


def get_logger(name):
    """Create a logger with the provided name. Logs all messages as JSON.

    Args:
        name: The logger name, typically `__name__` from the calling module.

    Returns:
        logging.Logger: A child logger of the preconfigured root logger.
    """
    return logger.getChild(name)
