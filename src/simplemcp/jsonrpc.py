"""Minimal JSON-RPC 2.0 message parsing and formatting."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any

from .exceptions import JSONRPCError

JSONRPC_VERSION = "2.0"

# Standard JSON-RPC 2.0 error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

# MCP / JSON-RPC server-defined error codes
SERVER_NOT_INITIALIZED = -32002

type RequestId = int | str


@dataclass(slots=True, frozen=True)
class JSONRPCRequest:
    """Incoming JSON-RPC 2.0 request expecting a response."""

    id: RequestId
    method: str
    params: dict[str, Any] | None = None


@dataclass(slots=True, frozen=True)
class JSONRPCNotification:
    """Incoming JSON-RPC 2.0 notification (no response must be sent)."""

    method: str
    params: dict[str, Any] | None = None


def _is_valid_id(value: Any) -> bool:
    return isinstance(value, (int, str)) and not isinstance(value, bool)


def parse_message(raw: str) -> JSONRPCRequest | JSONRPCNotification:
    """Parse a single newline-delimited JSON-RPC 2.0 message."""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise JSONRPCError(
            PARSE_ERROR,
            f"Parse error: {exc.msg}",
            request_id=None,
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise JSONRPCError(
            PARSE_ERROR,
            f"Parse error: {exc}",
            request_id=None,
        ) from exc

    if not isinstance(payload, dict):
        raise JSONRPCError(
            INVALID_REQUEST,
            "Invalid Request: JSON-RPC message must be a JSON object",
            request_id=None,
        )

    has_id = "id" in payload
    raw_id = payload.get("id")
    valid_id: RequestId | None = raw_id if (has_id and _is_valid_id(raw_id)) else None

    if has_id and valid_id is None:
        raise JSONRPCError(
            INVALID_REQUEST,
            "Invalid Request: 'id' must be a string or integer",
            request_id=None,
        )

    if payload.get("jsonrpc") != JSONRPC_VERSION:
        raise JSONRPCError(
            INVALID_REQUEST,
            "Invalid Request: 'jsonrpc' must be '2.0'",
            request_id=valid_id,
        )

    method = payload.get("method")
    if not isinstance(method, str) or not method:
        raise JSONRPCError(
            INVALID_REQUEST,
            "Invalid Request: 'method' must be a non-empty string",
            request_id=valid_id,
        )

    params = payload.get("params")
    if params is not None and not isinstance(params, dict):
        raise JSONRPCError(
            INVALID_PARAMS,
            "Invalid params: 'params' must be an object",
            request_id=valid_id,
        )

    if has_id:
        assert valid_id is not None
        return JSONRPCRequest(id=valid_id, method=method, params=params)

    return JSONRPCNotification(method=method, params=params)


def make_result(request_id: RequestId, result: dict[str, Any]) -> dict[str, Any]:
    """Build a JSON-RPC 2.0 success response dictionary."""
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "result": result,
    }


def make_error(
    request_id: RequestId | None,
    code: int,
    message: str,
    data: Any = None,
) -> dict[str, Any]:
    """Build a JSON-RPC 2.0 error response dictionary."""
    error: dict[str, Any] = {
        "code": code,
        "message": message,
    }
    if data is not None:
        error["data"] = data
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "error": error,
    }


def serialize_message(message: dict[str, Any]) -> str:
    """Serialize a JSON-RPC message to a compact single-line UTF-8-encodable JSON string."""
    raw = json.dumps(
        message,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    try:
        raw.encode("utf-8")
    except UnicodeEncodeError:
        return json.dumps(
            message,
            ensure_ascii=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    return raw
