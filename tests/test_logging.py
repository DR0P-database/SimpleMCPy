"""Unit tests for SimpleMCP zero-dependency logging."""

from __future__ import annotations

import io
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from simplemcp import SimpleMCP, StdioTransport, ToolError
from simplemcp import server as server_module

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_SCRIPT = REPO_ROOT / "examples" / "calculator.py"


def _run_messages(
    server: SimpleMCP,
    messages: list[dict[str, object] | str],
) -> list[dict[str, object]]:
    raw_lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
    in_buf = io.StringIO("\n".join(raw_lines) + "\n")
    out_buf = io.StringIO()
    transport = StdioTransport(input_stream=in_buf, output_stream=out_buf)

    server.run(transport=transport, redirect_stdout=False)

    return [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]


class TestLogging(unittest.TestCase):
    def test_package_logger_attaches_null_handler_and_module_uses_child_logger(self) -> None:
        pkg_logger = logging.getLogger("simplemcp")

        has_null = any(isinstance(h, logging.NullHandler) for h in pkg_logger.handlers)

        self.assertTrue(has_null)
        self.assertEqual(server_module.logger.name, "simplemcp.server")
        self.assertIs(server_module.logger.parent, pkg_logger)

    def test_server_emits_lifecycle_tool_and_debug_records(self) -> None:
        mcp = SimpleMCP("log-demo", version="0.2.0")

        @mcp.tool
        def add(a: int, b: int) -> int:
            return a + b

        @mcp.tool
        def fail() -> str:
            raise ToolError("boom")

        messages: list[dict[str, object] | str] = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-11-25", "clientInfo": {"name": "agy"}},
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "add", "arguments": {"a": 2, "b": 3}},
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "fail", "arguments": {}},
            },
            {"jsonrpc": "2.0", "id": 4, "method": "unknown/method"},
        ]

        with self.assertLogs("simplemcp", level="DEBUG") as captured:
            responses = _run_messages(mcp, messages)

        joined = "\n".join(captured.output)
        self.assertEqual(len(responses), 4)
        self.assertIn("Starting SimpleMCP server 'log-demo' v0.2.0", joined)
        self.assertIn("Initialized session: protocol=2025-11-25 client=agy", joined)
        self.assertIn("Tool 'add' completed in", joined)
        self.assertIn("Tool 'fail' failed in", joined)
        self.assertIn("Protocol error -32601", joined)
        self.assertIn("<< ", joined)
        self.assertIn(">> ", joined)
        self.assertIn("Stopping SimpleMCP server 'log-demo'", joined)

    def test_child_logger_propagates_filtered_by_parent_level(self) -> None:
        mcp = SimpleMCP("prop-demo")
        messages: list[dict[str, object] | str] = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": "bad"}},
            {"jsonrpc": "2.0", "id": 2, "method": "unknown/method"},
        ]

        with self.assertLogs("simplemcp", level="WARNING") as captured:
            _run_messages(mcp, messages)

        joined = "\n".join(captured.output)
        self.assertIn("simplemcp.server", joined)
        self.assertIn("Protocol error -32601", joined)
        self.assertNotIn("Starting SimpleMCP server", joined)

    def test_custom_logger_can_be_passed_to_server(self) -> None:
        custom_logger = logging.getLogger("custom.app.mcp")
        mcp = SimpleMCP("custom-log-demo", logger=custom_logger)
        messages: list[dict[str, object] | str] = [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        ]

        with self.assertLogs("custom.app.mcp", level="INFO") as captured:
            _run_messages(mcp, messages)

        joined = "\n".join(captured.output)
        self.assertIn("Starting SimpleMCP server 'custom-log-demo'", joined)

    def test_init_env_file_handler_writes_logs_and_survives_surrogates(self) -> None:
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": "\ud800", "method": "ping"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "add", "arguments": {"a": 2, "b": 3}},
            },
        ]
        stdin_payload = "\n".join(json.dumps(m) for m in messages) + "\n"

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "simplemcp.log"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT / "src")
            env["SIMPLEMCP_LOG_FILE"] = str(log_path)
            env["SIMPLEMCP_LOG_LEVEL"] = "DEBUG"

            proc = subprocess.run(
                [sys.executable, str(EXAMPLE_SCRIPT)],
                input=stdin_payload,
                text=True,
                capture_output=True,
                env=env,
                timeout=10,
                check=False,
            )
            log_text = log_path.read_text(encoding="utf-8")

        self.assertEqual(proc.returncode, 0, msg=f"stderr: {proc.stderr}")
        self.assertIn("Starting SimpleMCP server 'calculator'", log_text)
        self.assertIn("Tool 'add' completed in", log_text)
        self.assertIn("<< ", log_text)
        self.assertIn(">> ", log_text)


if __name__ == "__main__":
    unittest.main()
