"""Zero-dependency logging helpers for SimpleMCP."""

from __future__ import annotations

from collections.abc import Iterator
import contextlib
import logging
import os
import sys

LOGGER_NAME = "simplemcp"
ENV_LOG_LEVEL = "SIMPLEMCP_LOG_LEVEL"
ENV_LOG_FILE = "SIMPLEMCP_LOG_FILE"
DEFAULT_LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def get_logger(name: str = LOGGER_NAME) -> logging.Logger:
    """Return the package logger (or a named child logger)."""
    return logging.getLogger(name)


def _resolve_level(level: int | str) -> int:
    if isinstance(level, bool):
        raise ValueError(f"Invalid log level: {level!r}")
    if isinstance(level, int):
        if level < 0:
            raise ValueError(f"Invalid log level: {level!r}")
        return level
    if isinstance(level, str):
        normalized = level.strip().upper()
        mapping = logging.getLevelNamesMapping()
        if normalized in mapping:
            return mapping[normalized]
    raise ValueError(f"Unknown log level: {level!r}")


@contextlib.contextmanager
def session_logging(
    logger: logging.Logger,
    *,
    log_level: int | str | None = None,
    log_file: str | os.PathLike[str] | None = None,
) -> Iterator[None]:
    """Attach a temporary stderr/file handler for a server run and clean it up on exit."""
    raw_env_level = os.environ.get(ENV_LOG_LEVEL, "").strip() or None
    raw_env_file = os.environ.get(ENV_LOG_FILE, "").strip() or None

    effective_file: str | os.PathLike[str] | None = (
        log_file if log_file is not None else raw_env_file
    )

    invalid_env_level: str | None = None
    if log_level is not None:
        effective_level: int | None = _resolve_level(log_level)
    elif raw_env_level is not None:
        try:
            effective_level = _resolve_level(raw_env_level)
        except ValueError:
            effective_level = logging.INFO
            invalid_env_level = raw_env_level
    elif effective_file is not None:
        effective_level = logging.INFO
    else:
        effective_level = None

    if effective_level is None and effective_file is None:
        yield
        return

    assert effective_level is not None
    should_close = effective_file is not None
    if effective_file is not None:
        handler: logging.Handler = logging.FileHandler(
            effective_file,
            encoding="utf-8",
            errors="replace",
        )
    else:
        handler = logging.StreamHandler(sys.stderr)

    handler.setLevel(effective_level)
    handler.setFormatter(logging.Formatter(DEFAULT_LOG_FORMAT))

    previous_level = logger.level
    if previous_level == logging.NOTSET or previous_level > effective_level:
        logger.setLevel(effective_level)
    logger.addHandler(handler)

    try:
        if invalid_env_level is not None:
            logger.warning(
                "Invalid %s=%r; falling back to INFO",
                ENV_LOG_LEVEL,
                invalid_env_level,
            )
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        if should_close:
            handler.close()
