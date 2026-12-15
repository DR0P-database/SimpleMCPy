"""Unit tests for synchronous StdioTransport."""

from __future__ import annotations

import gc
import io
import unittest
from unittest import mock

from simplemcp.transport import StdioTransport


class _LegacyStreamWithoutReconfigure:
    def __init__(self, raw_buffer: io.BytesIO, encoding: str = "ascii") -> None:
        self.buffer = raw_buffer
        self.encoding = encoding


class TestStdioTransport(unittest.TestCase):
    def test_read_message_skips_blank_lines_and_strips_crlf(self) -> None:
        in_buf = io.StringIO('\n   \r\n{"jsonrpc":"2.0","id":1,"method":"ping"}\r\n')
        transport = StdioTransport(input_stream=in_buf, output_stream=io.StringIO())

        message = transport.read_message()

        self.assertEqual(message, '{"jsonrpc":"2.0","id":1,"method":"ping"}')

    def test_read_message_returns_none_on_eof(self) -> None:
        in_buf = io.StringIO("")
        transport = StdioTransport(input_stream=in_buf, output_stream=io.StringIO())

        message = transport.read_message()

        self.assertIsNone(message)

    def test_write_message_appends_newline(self) -> None:
        out_buf = io.StringIO()
        transport = StdioTransport(input_stream=io.StringIO(), output_stream=out_buf)

        transport.write_message('{"jsonrpc":"2.0","id":1,"result":{}}')

        self.assertEqual(out_buf.getvalue(), '{"jsonrpc":"2.0","id":1,"result":{}}\n')

    def test_default_streams_reconfigure_non_utf8_to_utf8(self) -> None:
        fake_in = io.TextIOWrapper(io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'), encoding="ascii")
        fake_out = io.TextIOWrapper(io.BytesIO(), encoding="ascii")

        with mock.patch("sys.stdin", fake_in), mock.patch("sys.stdout", fake_out):
            transport = StdioTransport()
            transport.write_message('{"text":"Привет"}')

        self.assertEqual(fake_in.encoding.lower(), "utf-8")
        self.assertEqual(fake_out.encoding.lower(), "utf-8")

    def test_explicit_streams_are_not_reconfigured(self) -> None:
        explicit_in = io.TextIOWrapper(io.BytesIO(b""), encoding="ascii")
        explicit_out = io.TextIOWrapper(io.BytesIO(), encoding="ascii")

        StdioTransport(input_stream=explicit_in, output_stream=explicit_out)

        self.assertEqual(explicit_in.encoding.lower(), "ascii")
        self.assertEqual(explicit_out.encoding.lower(), "ascii")

    def test_fallback_utf8_wrapper_does_not_close_borrowed_buffers(self) -> None:
        in_raw = io.BytesIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\n'.encode("utf-8"))
        out_raw = io.BytesIO()
        legacy_in = _LegacyStreamWithoutReconfigure(in_raw)
        legacy_out = _LegacyStreamWithoutReconfigure(out_raw)

        with mock.patch("sys.stdin", legacy_in), mock.patch("sys.stdout", legacy_out):
            transport = StdioTransport()
            line = transport.read_message()
            transport.write_message('{"text":"Привет"}')
            del transport
            gc.collect()

        self.assertEqual(line, '{"jsonrpc":"2.0","id":1,"method":"ping"}')
        self.assertFalse(in_raw.closed)
        self.assertFalse(out_raw.closed)
        self.assertEqual(out_raw.getvalue().decode("utf-8"), '{"text":"Привет"}\n')


if __name__ == "__main__":
    unittest.main()
