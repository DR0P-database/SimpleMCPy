"""SimpleMCP: zero-dependency synchronous MCP server over stdio."""

import logging
import os

from .exceptions import (
    JSONRPCError,
    MCPError,
    ToolError,
    ToolRegistrationError,
    ToolValidationError,
)
from .server import (
    DEFAULT_PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    SimpleMCP,
)
from .tools import Tool
from .transport import StdioTransport, Transport

_logger = logging.getLogger(__name__)
_logger.addHandler(logging.NullHandler())
if _log_file := os.environ.get("SIMPLEMCP_LOG_FILE", "").strip():
    _logger.setLevel(os.environ.get("SIMPLEMCP_LOG_LEVEL", "").strip().upper() or "INFO")
    _handler = logging.FileHandler(_log_file, encoding="utf-8", errors="replace")
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    _logger.addHandler(_handler)

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_PROTOCOL_VERSION",
    "JSONRPCError",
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
]
