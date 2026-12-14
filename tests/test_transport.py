"""Unit tests for synchronous StdioTransport."""

from __future__ import annotations

import io
import unittest

from simplemcp.transport import StdioTransport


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


if __name__ == "__main__":
    unittest.main()
