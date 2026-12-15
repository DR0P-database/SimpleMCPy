"""SimpleMCP: zero-dependency synchronous MCP server over stdio."""

import logging

from .exceptions import (
    JSONRPCError,
    MCPError,
    ToolError,
    ToolRegistrationError,
    ToolValidationError,
)
from .logging_utils import (
    ENV_LOG_FILE,
    ENV_LOG_LEVEL,
    LOGGER_NAME,
    get_logger,
)
from .server import (
    DEFAULT_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    SimpleMCP,
)
from .tools import Tool
from .transport import StdioTransport, Transport

_package_logger = logging.getLogger(LOGGER_NAME)
if not any(isinstance(h, logging.NullHandler) for h in _package_logger.handlers):
    _package_logger.addHandler(logging.NullHandler())

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_PROTOCOL_VERSION",
    "ENV_LOG_FILE",
    "ENV_LOG_LEVEL",
    "JSONRPCError",
    "LOGGER_NAME",
    "MCPError",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "SimpleMCP",
    "StdioTransport",
    "Tool",
    "ToolError",
    "ToolRegistrationError",
    "ToolValidationError",
    "Transport",
    "__version__",
    "get_logger",
]
