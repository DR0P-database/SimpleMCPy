"""Unit tests for SimpleMCP zero-dependency logging."""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import simplemcp
from simplemcp import LOGGER_NAME, SimpleMCP, StdioTransport, ToolError, get_logger


def _make_server(logger: logging.Logger | None = None) -> SimpleMCP:
    mcp = SimpleMCP("log-demo", version="0.2.0", logger=logger)

    @mcp.tool
    def add(a: int, b: int) -> int:
        return a + b

    @mcp.tool
    def fail() -> str:
        raise ToolError("boom")

    return mcp


def _run_session(
    server: SimpleMCP,
    messages: list[dict[str, object] | str],
    *,
    log_level: int | str | None = None,
    log_file: str | Path | None = None,
) -> tuple[list[dict[str, object]], str]:
    raw_lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
    in_buf = io.StringIO("\n".join(raw_lines) + "\n")
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    transport = StdioTransport(input_stream=in_buf, output_stream=out_buf)

    with contextlib.redirect_stderr(err_buf):
        server.run(
            transport=transport,
            redirect_stdout=True,
            log_level=log_level,
            log_file=log_file,
        )

    responses = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    return responses, err_buf.getvalue()


class TestLogging(unittest.TestCase):
    def test_package_logger_attaches_null_handler_by_default(self) -> None:
        logger = logging.getLogger(LOGGER_NAME)

        has_null = any(isinstance(h, logging.NullHandler) for h in logger.handlers)

        self.assertEqual(LOGGER_NAME, "simplemcp")
        self.assertIs(get_logger(), logger)
        self.assertTrue(has_null)
        self.assertTrue(hasattr(simplemcp, "get_logger"))

    def test_run_with_log_file_writes_lifecycle_debug_and_cleans_up(self) -> None:
        custom_logger = logging.getLogger("simplemcp.test.file")
        custom_logger.setLevel(logging.WARNING)
        handlers_before = list(custom_logger.handlers)
        mcp = _make_server(logger=custom_logger)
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
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "server.log"

            responses, _ = _run_session(mcp, messages, log_level="DEBUG", log_file=log_path)
            log_text = log_path.read_text(encoding="utf-8")

        self.assertEqual(len(responses), 3)
        self.assertEqual(list(custom_logger.handlers), handlers_before)
        self.assertEqual(custom_logger.level, logging.WARNING)
        self.assertIn("Starting SimpleMCP server 'log-demo' v0.2.0", log_text)
        self.assertIn("Initialized session: protocol=2025-11-25 client=agy", log_text)
        self.assertIn("Tool 'add' completed in", log_text)
        self.assertIn("Tool 'fail' failed in", log_text)
        self.assertIn("<< ", log_text)
        self.assertIn(">> ", log_text)
        self.assertIn("Stopping SimpleMCP server 'log-demo'", log_text)

    def test_repeated_runs_do_not_duplicate_handlers_or_lines(self) -> None:
        custom_logger = logging.getLogger("simplemcp.test.repeat")
        mcp = _make_server(logger=custom_logger)
        messages: list[dict[str, object] | str] = [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "repeat.log"

            _run_session(mcp, messages, log_level="INFO", log_file=log_path)
            _run_session(mcp, messages, log_level="INFO", log_file=log_path)
            lines = log_path.read_text(encoding="utf-8").splitlines()

        start_lines = [line for line in lines if "Starting SimpleMCP server" in line]
        self.assertEqual(len(start_lines), 2)
        self.assertEqual(custom_logger.handlers, [])

    def test_run_with_log_level_without_file_writes_to_stderr_not_stdout(self) -> None:
        custom_logger = logging.getLogger("simplemcp.test.stderr")
        mcp = _make_server(logger=custom_logger)
        messages: list[dict[str, object] | str] = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "add", "arguments": {"a": 1, "b": 2}},
            },
        ]

        responses, stderr_text = _run_session(mcp, messages, log_level="INFO")

        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[1]["result"]["content"], [{"type": "text", "text": "3"}])
        self.assertIn("Starting SimpleMCP server 'log-demo'", stderr_text)
        self.assertIn("Tool 'add' completed in", stderr_text)

    def test_env_variables_configure_logging_and_explicit_args_take_precedence(self) -> None:
        custom_logger = logging.getLogger("simplemcp.test.env")
        mcp = _make_server(logger=custom_logger)
        messages: list[dict[str, object] | str] = [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            env_log = Path(tmpdir) / "env.log"
            arg_log = Path(tmpdir) / "arg.log"
            env = {
                "SIMPLEMCP_LOG_LEVEL": "DEBUG",
                "SIMPLEMCP_LOG_FILE": str(env_log),
            }

            with mock.patch.dict(os.environ, env, clear=False):
                _run_session(mcp, messages)
                _run_session(mcp, messages, log_level="INFO", log_file=arg_log)

            env_text = env_log.read_text(encoding="utf-8")
            arg_text = arg_log.read_text(encoding="utf-8")

        self.assertIn("<< ", env_text)
        self.assertIn("Starting SimpleMCP server", arg_text)
        self.assertNotIn("<< ", arg_text)

    def test_invalid_explicit_log_level_raises_value_error(self) -> None:
        custom_logger = logging.getLogger("simplemcp.test.invalid")
        mcp = _make_server(logger=custom_logger)

        for bad_level in ("VERBOSE", True):
            with self.subTest(bad_level=bad_level):
                with self.assertRaises(ValueError):
                    _run_session(mcp, [], log_level=bad_level)

    def test_invalid_env_log_level_falls_back_to_info(self) -> None:
        custom_logger = logging.getLogger("simplemcp.test.invalid_env")
        mcp = _make_server(logger=custom_logger)
        messages: list[dict[str, object] | str] = [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "fallback.log"
            env = {
                "SIMPLEMCP_LOG_LEVEL": "NOT_A_LEVEL",
                "SIMPLEMCP_LOG_FILE": str(log_path),
            }

            with mock.patch.dict(os.environ, env, clear=False):
                responses, _ = _run_session(mcp, messages)

            log_text = log_path.read_text(encoding="utf-8")

        self.assertEqual(responses[0]["result"], {})
        self.assertIn("falling back to INFO", log_text)
        self.assertIn("Starting SimpleMCP server", log_text)

    def test_debug_file_logging_survives_unpaired_surrogates(self) -> None:
        custom_logger = logging.getLogger("simplemcp.test.surrogate")
        mcp = _make_server(logger=custom_logger)
        messages: list[dict[str, object] | str] = [
            '{"jsonrpc":"2.0","id":"\ud800","method":"ping"}',
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "surrogate.log"

            responses, _ = _run_session(mcp, messages, log_level="DEBUG", log_file=log_path)
            log_text = log_path.read_text(encoding="utf-8")

        self.assertEqual(responses[0]["result"], {})
        self.assertIn("<< ", log_text)

    def test_standard_assert_logs_captures_server_events_without_run_flags(self) -> None:
        mcp = _make_server()
        messages: list[dict[str, object] | str] = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": "bad"}},
            {"jsonrpc": "2.0", "id": 2, "method": "unknown/method"},
        ]

        with self.assertLogs(LOGGER_NAME, level="INFO") as captured:
            _run_session(mcp, messages)

        joined = "\n".join(captured.output)
        self.assertIn("Initialized session:", joined)
        self.assertIn("client=unknown", joined)
        self.assertIn("Protocol error -32601", joined)


if __name__ == "__main__":
    unittest.main()
