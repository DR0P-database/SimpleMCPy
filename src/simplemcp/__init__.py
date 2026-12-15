"""SimpleMCP: zero-dependency synchronous MCP server over stdio."""

import logging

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

logging.getLogger(__name__).addHandler(logging.NullHandler())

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
