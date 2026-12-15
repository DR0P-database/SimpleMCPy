"""Unit tests for SimpleMCP protocol handling and decorator API."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from simplemcp import DEFAULT_PROTOCOL_VERSION, SimpleMCP, StdioTransport
from simplemcp.jsonrpc import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    SERVER_NOT_INITIALIZED,
)


def _send_lines(
    server: SimpleMCP,
    messages: list[dict[str, object] | str],
) -> tuple[list[dict[str, object]], str]:
    raw_lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
    in_buf = io.StringIO("\n".join(raw_lines) + "\n")
    out_buf = io.StringIO()
    err_buf = io.StringIO()

    transport = StdioTransport(input_stream=in_buf, output_stream=out_buf)
    with contextlib.redirect_stderr(err_buf):
        server.run(transport=transport, redirect_stdout=True)

    responses = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    return responses, err_buf.getvalue()


class TestSimpleMCPServer(unittest.TestCase):
    def _make_server(self) -> SimpleMCP:
        mcp = SimpleMCP("test-server", version="1.2.3", instructions="Use carefully")

        @mcp.tool
        def add(a: int, b: int) -> int:
            """Add two integers."""
            print("debug print inside tool")
            return a + b

        return mcp

    def test_tool_decorator_styles_preserve_original_functions(self) -> None:
        mcp = SimpleMCP("demo")

        @mcp.tool
        def double(n: int) -> int:
            """Double a number."""
            return n * 2

        @mcp.tool(name="triple_it", description="Triple a number")
        def triple(n: int) -> int:
            return n * 3

        @mcp.tool()
        def inc(n: int) -> int:
            return n + 1

        results = (double(4), triple(4), inc(4))

        self.assertEqual(results, (8, 12, 5))

    def test_add_tool_registers_callable_imperatively(self) -> None:
        mcp = SimpleMCP("demo")

        def square(n: int) -> int:
            return n * n

        mcp.add_tool(square, name="sq", description="Square a number")
        responses, _ = _send_lines(
            mcp,
            [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            ],
        )

        tools = responses[1]["result"]["tools"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["name"], "sq")
        self.assertEqual(tools[0]["description"], "Square a number")

    def test_initialize_negotiates_supported_protocol_version(self) -> None:
        mcp = self._make_server()
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "unit-test", "version": "1.0"},
            },
        }

        responses, _ = _send_lines(mcp, [request])

        init_res = responses[0]["result"]
        self.assertEqual(init_res["protocolVersion"], "2025-06-18")
        self.assertEqual(init_res["serverInfo"], {"name": "test-server", "version": "1.2.3"})
        self.assertEqual(init_res["capabilities"], {"tools": {}})
        self.assertEqual(init_res["instructions"], "Use carefully")

    def test_initialize_falls_back_to_default_protocol_version(self) -> None:
        mcp = self._make_server()
        cases = ["1999-01-01", "2025-03-26"]

        for requested in cases:
            with self.subTest(requested=requested):
                request = {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": requested},
                }

                responses, _ = _send_lines(mcp, [request])

                self.assertEqual(responses[0]["result"]["protocolVersion"], DEFAULT_PROTOCOL_VERSION)

    def test_run_resets_session_state_between_transports(self) -> None:
        mcp = self._make_server()
        _send_lines(
            mcp,
            [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}],
        )

        responses, _ = _send_lines(
            mcp,
            [{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}],
        )

        self.assertEqual(responses[0]["error"]["code"], SERVER_NOT_INITIALIZED)

    def test_unserializable_dispatch_result_returns_internal_error(self) -> None:
        mcp = self._make_server()
        mcp._tools.list_tools = lambda: [{"name": "broken", "inputSchema": {"bad": object()}}]
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]

        responses, _ = _send_lines(mcp, messages)

        self.assertEqual(responses[1]["error"]["code"], INTERNAL_ERROR)

    def test_unpaired_surrogate_request_id_writes_valid_utf8_response(self) -> None:
        mcp = self._make_server()
        in_raw = io.BytesIO(b'{"jsonrpc":"2.0","id":"\\ud800","method":"ping"}\n')
        out_raw = io.BytesIO()
        in_stream = io.TextIOWrapper(in_raw, encoding="utf-8")
        out_stream = io.TextIOWrapper(out_raw, encoding="utf-8")
        transport = StdioTransport(input_stream=in_stream, output_stream=out_stream)

        mcp.run(transport=transport, redirect_stdout=False)

        response = json.loads(out_raw.getvalue().decode("utf-8").strip())
        self.assertEqual(response, {"jsonrpc": "2.0", "id": "\ud800", "result": {}})

    def test_notifications_produce_no_response(self) -> None:
        mcp = self._make_server()
        messages = [
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 99}},
        ]

        responses, _ = _send_lines(mcp, messages)

        self.assertEqual(responses, [])

    def test_ping_succeeds_before_initialize(self) -> None:
        mcp = self._make_server()
        request = {"jsonrpc": "2.0", "id": 1, "method": "ping"}

        responses, _ = _send_lines(mcp, [request])

        self.assertEqual(responses[0]["result"], {})

    def test_tools_list_before_initialize_returns_not_initialized_error(self) -> None:
        mcp = self._make_server()
        request = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}

        responses, _ = _send_lines(mcp, [request])

        self.assertEqual(responses[0]["error"]["code"], SERVER_NOT_INITIALIZED)

    def test_tools_list_and_call_after_initialize_succeed(self) -> None:
        mcp = self._make_server()
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "add", "arguments": {"a": 10, "b": 32}},
            },
        ]

        responses, stderr_text = _send_lines(mcp, messages)

        self.assertEqual(len(responses), 3)
        self.assertEqual(responses[1]["result"]["tools"][0]["name"], "add")
        self.assertFalse(responses[2]["result"]["isError"])
        self.assertEqual(responses[2]["result"]["content"], [{"type": "text", "text": "42"}])
        self.assertIn("debug print inside tool", stderr_text)

    def test_invalid_json_returns_parse_error(self) -> None:
        mcp = self._make_server()

        responses, _ = _send_lines(mcp, ["{not-json"])

        self.assertEqual(responses[0]["error"]["code"], PARSE_ERROR)

    def test_unknown_method_returns_method_not_found(self) -> None:
        mcp = self._make_server()
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "unknown/method"},
        ]

        responses, _ = _send_lines(mcp, messages)

        self.assertEqual(responses[1]["error"]["code"], METHOD_NOT_FOUND)

    def test_tools_call_missing_name_returns_invalid_params(self) -> None:
        mcp = self._make_server()
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {}},
        ]

        responses, _ = _send_lines(mcp, messages)

        self.assertEqual(responses[1]["error"]["code"], INVALID_PARAMS)

    def test_tools_call_non_object_arguments_returns_invalid_params(self) -> None:
        mcp = self._make_server()
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "add", "arguments": [1, 2]},
            },
        ]

        responses, _ = _send_lines(mcp, messages)

        self.assertEqual(responses[1]["error"]["code"], INVALID_PARAMS)


if __name__ == "__main__":
    unittest.main()
