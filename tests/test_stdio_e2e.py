"""End-to-end subprocess tests for SimpleMCP over real stdin/stdout pipes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_SCRIPT = REPO_ROOT / "examples" / "calculator.py"


def _run_calculator(messages: list[dict[str, object]]) -> tuple[subprocess.CompletedProcess[str], list[dict[str, object]]]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    stdin_payload = "\n".join(json.dumps(m) for m in messages) + "\n"

    proc = subprocess.run(
        [sys.executable, str(EXAMPLE_SCRIPT)],
        input=stdin_payload,
        text=True,
        capture_output=True,
        env=env,
        timeout=10,
        check=False,
    )
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return proc, responses


class TestStdioE2E(unittest.TestCase):
    def test_calculator_initialize_and_tools_list(self) -> None:
        messages = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "e2e-client", "version": "0.1"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]

        proc, responses = _run_calculator(messages)

        self.assertEqual(proc.returncode, 0, msg=f"stderr: {proc.stderr}")
        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2025-11-25")
        tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
        self.assertEqual(tool_names, ["add", "calc", "divide", "range_stats"])

    def test_calculator_tool_calls_and_tool_error(self) -> None:
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "add", "arguments": {"a": 10, "b": 32}},
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "calc", "arguments": {"x": 6, "y": 7, "op": "mul"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "divide", "arguments": {"a": 1, "b": 0}},
            },
        ]

        proc, responses = _run_calculator(messages)

        self.assertEqual(proc.returncode, 0, msg=f"stderr: {proc.stderr}")
        self.assertEqual(responses[1]["result"]["content"][0]["text"], "42")
        self.assertFalse(responses[1]["result"]["isError"])
        self.assertEqual(responses[2]["result"]["content"][0]["text"], "42.0")
        self.assertTrue(responses[3]["result"]["isError"])
        self.assertEqual(
            responses[3]["result"]["content"][0]["text"],
            "Division by zero is not allowed",
        )

    def test_calculator_dataclass_tool_redirects_print_to_stderr(self) -> None:
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "range_stats",
                    "arguments": {
                        "bounds": {"start": 1, "end": 4},
                        "mode": "inclusive",
                    },
                },
            },
        ]

        proc, responses = _run_calculator(messages)

        self.assertEqual(proc.returncode, 0, msg=f"stderr: {proc.stderr}")
        self.assertFalse(responses[1]["result"]["isError"])
        stats = json.loads(responses[1]["result"]["content"][0]["text"])
        self.assertEqual(stats, {"count": 4, "total": 10, "average": 2.5})
        self.assertIn("Computing stats for RangeInput", proc.stderr)

    def test_calculator_range_stats_negative_step_inclusive_and_large_range(self) -> None:
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "range_stats",
                    "arguments": {
                        "bounds": {"start": 4, "end": 1, "step": -1},
                        "mode": "inclusive",
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "range_stats",
                    "arguments": {
                        "bounds": {"start": 1, "end": 1000000000, "step": 1},
                        "mode": "inclusive",
                    },
                },
            },
        ]

        proc, responses = _run_calculator(messages)

        self.assertEqual(proc.returncode, 0, msg=f"stderr: {proc.stderr}")
        self.assertFalse(responses[1]["result"]["isError"])
        self.assertEqual(
            json.loads(responses[1]["result"]["content"][0]["text"]),
            {"count": 4, "total": 10, "average": 2.5},
        )
        self.assertFalse(responses[2]["result"]["isError"])
        self.assertEqual(
            json.loads(responses[2]["result"]["content"][0]["text"]),
            {"count": 1000000000, "total": 500000000500000000, "average": 500000000.5},
        )


if __name__ == "__main__":
    unittest.main()
