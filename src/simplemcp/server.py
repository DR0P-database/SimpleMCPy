"""Core SimpleMCP server with FastMCP-like decorator API."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import contextlib
import logging
import os
import sys
import time
from typing import Any, TypeVar, overload

from .exceptions import JSONRPCError
from .jsonrpc import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    METHOD_NOT_FOUND,
    SERVER_NOT_INITIALIZED,
    JSONRPCNotification,
    JSONRPCRequest,
    make_error,
    make_result,
    parse_message,
    serialize_message,
)
from .tools import Tool, ToolRegistry
from .transport import StdioTransport, Transport

logger = logging.getLogger(__name__)

SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2025-11-25",
    "2025-06-18",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION: str = SUPPORTED_PROTOCOL_VERSIONS[0]

F = TypeVar("F", bound=Callable[..., Any])


@contextlib.contextmanager
def _session_logging(
    target_logger: logging.Logger,
    *,
    log_level: int | str | None = None,
    log_file: str | os.PathLike[str] | None = None,
) -> Iterator[None]:
    level = (
        log_level
        if log_level is not None
        else (os.environ.get("SIMPLEMCP_LOG_LEVEL", "").strip() or None)
    )
    path = (
        log_file
        if log_file is not None
        else (os.environ.get("SIMPLEMCP_LOG_FILE", "").strip() or None)
    )
    if level is None and path is None:
        yield
        return

    if isinstance(level, bool):
        raise ValueError(f"Invalid log level: {level!r}")
    resolved = (
        level.strip().upper()
        if isinstance(level, str)
        else (level if level is not None else logging.INFO)
    )

    probe = logging.NullHandler()
    probe.setLevel(resolved)

    handler: logging.Handler = (
        logging.FileHandler(path, encoding="utf-8", errors="replace")
        if path is not None
        else logging.StreamHandler(sys.stderr)
    )
    handler.setLevel(probe.level)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))

    prev_level = target_logger.level
    target_logger.setLevel(min(prev_level, handler.level) if prev_level else handler.level)
    target_logger.addHandler(handler)
    try:
        yield
    finally:
        target_logger.removeHandler(handler)
        target_logger.setLevel(prev_level)
        if path is not None:
            handler.close()


class SimpleMCP:
    """Ultra-lightweight synchronous MCP server supporting Tools over stdio."""

    def __init__(
        self,
        name: str,
        *,
        version: str = "0.1.0",
        instructions: str | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.name = name
        self.version = version
        self.instructions = instructions
        self._logger = logger if logger is not None else globals()["logger"]
        self._tools = ToolRegistry()
        self._initialized = False
        self._client_initialized = False
        self._protocol_version: str = DEFAULT_PROTOCOL_VERSION

    @property
    def protocol_version(self) -> str:
        """Negotiated MCP protocol version for the current session."""
        return self._protocol_version

    @overload
    def tool(self, fn: F, /) -> F: ...

    @overload
    def tool(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> Callable[[F], F]: ...

    def tool(
        self,
        fn: F | None = None,
        /,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> F | Callable[[F], F]:
        """Register a function as an MCP tool (supports `@mcp.tool` and `@mcp.tool(...)`)."""

        def decorator(func: F) -> F:
            registered = self._tools.register(func, name=name, description=description)
            self._logger.debug("Registered tool '%s'", registered.name)
            return func

        if fn is not None:
            return decorator(fn)
        return decorator

    def add_tool(
        self,
        fn: Callable[..., Any],
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> Tool:
        """Imperatively register a callable as an MCP tool."""
        registered = self._tools.register(fn, name=name, description=description)
        self._logger.debug("Registered tool '%s'", registered.name)
        return registered

    def handle_raw_message(self, raw: str) -> str | None:
        """Process a single raw JSON-RPC message and return a serialized response or None."""
        self._logger.debug("<< %s", raw)
        try:
            message = parse_message(raw)
        except JSONRPCError as exc:
            self._logger.warning("Protocol error %d: %s", exc.code, exc.message)
            response = serialize_message(
                make_error(exc.request_id, exc.code, exc.message, exc.data)
            )
            self._logger.debug(">> %s", response)
            return response

        if isinstance(message, JSONRPCNotification):
            self._handle_notification(message)
            return None

        try:
            result = self._dispatch(message)
            response = serialize_message(make_result(message.id, result))
        except JSONRPCError as exc:
            self._logger.warning("Protocol error %d: %s", exc.code, exc.message)
            response = serialize_message(
                make_error(message.id, exc.code, exc.message, exc.data)
            )
        except Exception as exc:
            self._logger.exception("Unhandled internal error in '%s'", message.method)
            response = serialize_message(
                make_error(message.id, INTERNAL_ERROR, f"Internal error: {exc}")
            )

        self._logger.debug(">> %s", response)
        return response

    def _handle_notification(self, notification: JSONRPCNotification) -> None:
        if notification.method == "notifications/initialized":
            self._client_initialized = True
            self._logger.info("Client confirmed initialization")
        else:
            self._logger.debug("Ignored notification '%s'", notification.method)

    def _dispatch(self, request: JSONRPCRequest) -> dict[str, Any]:
        match request.method:
            case "initialize":
                return self._handle_initialize(request.params or {})
            case "ping":
                return {}
            case "tools/list":
                self._ensure_initialized()
                return {"tools": self._tools.list_tools()}
            case "tools/call":
                self._ensure_initialized()
                return self._handle_tools_call(request.params or {})
            case _:
                raise JSONRPCError(
                    METHOD_NOT_FOUND,
                    f"Method not found: '{request.method}'",
                )

    def _ensure_initialized(self) -> None:
        if not self._initialized:
            raise JSONRPCError(
                SERVER_NOT_INITIALIZED,
                "Server not initialized; call 'initialize' first",
            )

    def _handle_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        requested = params.get("protocolVersion")
        if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
            negotiated = requested
        else:
            negotiated = DEFAULT_PROTOCOL_VERSION

        self._protocol_version = negotiated
        self._initialized = True

        client_info = params.get("clientInfo")
        client_name = (
            client_info.get("name", "unknown")
            if isinstance(client_info, dict)
            else "unknown"
        )
        self._logger.info(
            "Initialized session: protocol=%s client=%s",
            negotiated,
            client_name,
        )

        result: dict[str, Any] = {
            "protocolVersion": negotiated,
            "capabilities": {
                "tools": {},
            },
            "serverInfo": {
                "name": self.name,
                "version": self.version,
            },
        }
        if self.instructions is not None:
            result["instructions"] = self.instructions
        return result

    def _handle_tools_call(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise JSONRPCError(
                INVALID_PARAMS,
                "Invalid params: 'name' must be a non-empty string",
            )

        arguments = params.get("arguments")
        if arguments is not None and not isinstance(arguments, dict):
            raise JSONRPCError(
                INVALID_PARAMS,
                "Invalid params: 'arguments' must be an object",
            )

        start = time.perf_counter()
        result = self._tools.call(name, arguments)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        if result.get("isError"):
            self._logger.warning("Tool '%s' failed in %.2fms", name, elapsed_ms)
        else:
            self._logger.info("Tool '%s' completed in %.2fms", name, elapsed_ms)
        return result

    def _reset_session(self) -> None:
        self._initialized = False
        self._client_initialized = False
        self._protocol_version = DEFAULT_PROTOCOL_VERSION

    def run(
        self,
        *,
        transport: Transport | None = None,
        redirect_stdout: bool = True,
        log_level: int | str | None = None,
        log_file: str | os.PathLike[str] | None = None,
    ) -> None:
        """Run the synchronous MCP server loop over stdio (or a custom transport)."""
        self._reset_session()
        active_transport = transport if transport is not None else StdioTransport()

        def _serve() -> None:
            self._logger.info("Starting SimpleMCP server '%s' v%s", self.name, self.version)
            try:
                while (raw := active_transport.read_message()) is not None:
                    response = self.handle_raw_message(raw)
                    if response is not None:
                        active_transport.write_message(response)
            except (KeyboardInterrupt, BrokenPipeError):
                pass
            finally:
                self._logger.info("Stopping SimpleMCP server '%s'", self.name)

        session_logger = (
            logging.getLogger("simplemcp")
            if self._logger is logger
            else self._logger
        )
        try:
            with _session_logging(session_logger, log_level=log_level, log_file=log_file):
                if redirect_stdout:
                    with contextlib.redirect_stdout(sys.stderr):
                        _serve()
                else:
                    _serve()
        finally:
            self._reset_session()
