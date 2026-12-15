"""Synchronous stdio transport for newline-delimited JSON-RPC 2.0 messages."""

from __future__ import annotations

import io
import sys
from typing import Any, Protocol, TextIO


class _NonClosingTextIOWrapper(io.TextIOWrapper):
    """TextIOWrapper that detaches instead of closing a borrowed binary buffer."""

    def __init__(self, buffer: Any, *, encoding: str = "utf-8") -> None:
        super().__init__(buffer, encoding=encoding)
        self._detached = False

    def close(self) -> None:
        if self._detached:
            return
        self._detached = True
        try:
            self.flush()
        except (ValueError, OSError):
            pass
        try:
            self.detach()
        except ValueError:
            pass


def _ensure_utf8_stream(stream: TextIO) -> TextIO:
    encoding = (getattr(stream, "encoding", None) or "").lower().replace("_", "-")
    if encoding == "utf-8":
        return stream
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8")
        return stream
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        return _NonClosingTextIOWrapper(buffer, encoding="utf-8")
    return stream


class Transport(Protocol):
    """Minimal synchronous line-oriented message transport."""

    def read_message(self) -> str | None:
        """Read the next JSON-RPC message line, or return None on EOF."""
        ...

    def write_message(self, data: str) -> None:
        """Write a single-line JSON-RPC message and flush."""
        ...


class StdioTransport:
    """Newline-delimited JSON-RPC transport over standard input/output streams."""

    def __init__(
        self,
        input_stream: TextIO | None = None,
        output_stream: TextIO | None = None,
    ) -> None:
        self._input = (
            input_stream if input_stream is not None else _ensure_utf8_stream(sys.stdin)
        )
        self._output = (
            output_stream if output_stream is not None else _ensure_utf8_stream(sys.stdout)
        )

    def read_message(self) -> str | None:
        """Read the next non-empty line from input stream; returns None on EOF."""
        while True:
            line = self._input.readline()
            if line == "":
                return None
            stripped = line.strip()
            if stripped:
                return stripped

    def write_message(self, data: str) -> None:
        """Write a single JSON line to output stream and flush immediately."""
        self._output.write(data + "\n")
        self._output.flush()
