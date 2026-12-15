"""Exception hierarchy for SimpleMCP."""

from __future__ import annotations

from typing import Any


class MCPError(Exception):
    """Base exception for all SimpleMCP errors."""


class JSONRPCError(MCPError):
    """Protocol-level JSON-RPC 2.0 error."""

    def __init__(
        self,
        code: int,
        message: str,
        *,
        data: Any = None,
        request_id: int | str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data
        self.request_id = request_id


class ToolRegistrationError(MCPError):
    """Raised when a tool cannot be registered (invalid signature, duplicate name, etc.)."""


class ToolValidationError(MCPError):
    """Raised when tool call arguments fail validation or coercion."""


class ToolError(MCPError):
    """Public exception for tools to signal an expected execution error to the LLM."""
