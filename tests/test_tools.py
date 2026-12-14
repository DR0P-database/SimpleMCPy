"""Unit tests for ToolRegistry, shallow coercion, and result serialization."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum
import json
from typing import Annotated, Literal, TypedDict
import unittest

from simplemcp.exceptions import JSONRPCError, ToolError, ToolRegistrationError
from simplemcp.jsonrpc import INVALID_PARAMS
from simplemcp.tools import ToolRegistry, format_tool_result


class Mode(StrEnum):
    FAST = "fast"
    SAFE = "safe"


class Level(IntEnum):
    ONE = 1
    TWO = 2


class Payload(TypedDict):
    key: str


@dataclass
class Point:
    x: int
    y: int = 0


class TestTools(unittest.TestCase):
    def test_register_and_list_tool_metadata(self) -> None:
        registry = ToolRegistry()

        def double(n: int) -> int:
            """Double a number."""
            return n * 2

        registry.register(double)
        listed = registry.list_tools()

        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["name"], "double")
        self.assertEqual(listed[0]["description"], "Double a number.")
        self.assertEqual(listed[0]["inputSchema"]["required"], ["n"])

    def test_register_custom_name_and_description(self) -> None:
        registry = ToolRegistry()

        def fn(n: int) -> int:
            return n * 3

        registry.register(fn, name="triple_it", description="Triple a number")
        listed = registry.list_tools()

        self.assertEqual(listed[0]["name"], "triple_it")
        self.assertEqual(listed[0]["description"], "Triple a number")

    def test_register_duplicate_name_raises_error(self) -> None:
        registry = ToolRegistry()

        def foo() -> str:
            return "ok"

        registry.register(foo)

        with self.assertRaises(ToolRegistrationError):
            registry.register(foo)

    def test_register_async_function_raises_error(self) -> None:
        registry = ToolRegistry()

        async def async_foo() -> str:
            return "nope"

        with self.assertRaises(ToolRegistrationError):
            registry.register(async_foo)

    def test_call_coerces_top_level_arguments_shallowly(self) -> None:
        registry = ToolRegistry()

        def handler(
            count: Annotated[int, "count"],
            ratio: float,
            flag: bool,
            mode: Mode,
            level: Level,
            choice: Literal["a", 1],
            tags: set[str],
            pair: tuple[int, int],
            meta: Payload,
            pt: Point,
            opt: int | None = None,
        ) -> dict[str, object]:
            return {
                "count": count,
                "ratio": ratio,
                "flag": flag,
                "mode": mode,
                "level": level,
                "choice": choice,
                "tags_is_set": isinstance(tags, set),
                "pair_is_tuple": isinstance(pair, tuple),
                "meta": meta,
                "pt_is_dc": isinstance(pt, Point),
                "pt_x": pt.x,
                "opt": opt,
            }

        registry.register(handler)

        result = registry.call(
            "handler",
            {
                "count": "42",
                "ratio": "3.5",
                "flag": True,
                "mode": "fast",
                "level": 2,
                "choice": 1,
                "tags": ["a", "b", "a"],
                "pair": [1, 2],
                "meta": {"key": "val", "nested": {"untouched": "123"}},
                "pt": {"x": 5, "y": 9},
            },
        )

        self.assertFalse(result["isError"])
        data = json.loads(result["content"][0]["text"])
        self.assertEqual(data["count"], 42)
        self.assertEqual(data["ratio"], 3.5)
        self.assertTrue(data["flag"])
        self.assertEqual(data["mode"], "fast")
        self.assertEqual(data["level"], 2)
        self.assertTrue(data["tags_is_set"])
        self.assertTrue(data["pair_is_tuple"])
        self.assertTrue(data["pt_is_dc"])
        self.assertEqual(data["pt_x"], 5)
        self.assertIsNone(data["opt"])

    def test_call_keeps_string_for_int_or_str_union(self) -> None:
        registry = ToolRegistry()

        def echo_type(value: int | str) -> str:
            return type(value).__name__

        registry.register(echo_type)

        result = registry.call("echo_type", {"value": "42"})

        self.assertFalse(result["isError"])
        self.assertEqual(result["content"], [{"type": "text", "text": "str"}])

    def test_call_rejects_bool_for_int_literal_and_intenum(self) -> None:
        registry = ToolRegistry()

        def f_int(x: int) -> int:
            return x

        def f_lit(x: Literal[1]) -> int:
            return x

        def f_enum(x: Level) -> int:
            return int(x)

        for fn in (f_int, f_lit, f_enum):
            registry.register(fn)

        for tool_name in ("f_int", "f_lit", "f_enum"):
            with self.subTest(tool_name=tool_name):
                with self.assertRaises(JSONRPCError) as ctx:
                    registry.call(tool_name, {"x": True})

                self.assertEqual(ctx.exception.code, INVALID_PARAMS)

    def test_call_rejects_non_bool_values_for_bool(self) -> None:
        registry = ToolRegistry()

        def f_bool(flag: bool) -> bool:
            return flag

        registry.register(f_bool)

        for bad_value in ("false", 1, 0):
            with self.subTest(bad_value=bad_value):
                with self.assertRaises(JSONRPCError) as ctx:
                    registry.call("f_bool", {"flag": bad_value})

                self.assertEqual(ctx.exception.code, INVALID_PARAMS)

    def test_call_missing_required_argument_raises_invalid_params(self) -> None:
        registry = ToolRegistry()

        def greet(name: str) -> str:
            return f"Hi {name}"

        registry.register(greet)

        with self.assertRaises(JSONRPCError) as ctx:
            registry.call("greet", {})

        self.assertEqual(ctx.exception.code, INVALID_PARAMS)

    def test_call_unknown_argument_raises_invalid_params(self) -> None:
        registry = ToolRegistry()

        def greet(name: str) -> str:
            return f"Hi {name}"

        registry.register(greet)

        with self.assertRaises(JSONRPCError) as ctx:
            registry.call("greet", {"name": "Bob", "extra": 1})

        self.assertEqual(ctx.exception.code, INVALID_PARAMS)

    def test_call_unknown_tool_raises_invalid_params(self) -> None:
        registry = ToolRegistry()

        with self.assertRaises(JSONRPCError) as ctx:
            registry.call("does_not_exist", {})

        self.assertEqual(ctx.exception.code, INVALID_PARAMS)

    def test_call_tool_error_returns_is_error_true(self) -> None:
        registry = ToolRegistry()

        def fail_expected() -> str:
            raise ToolError("Custom friendly error")

        registry.register(fail_expected)

        result = registry.call("fail_expected", None)

        self.assertTrue(result["isError"])
        self.assertEqual(
            result["content"],
            [{"type": "text", "text": "Custom friendly error"}],
        )

    def test_call_unexpected_exception_returns_is_error_true_with_type(self) -> None:
        registry = ToolRegistry()

        def fail_unexpected() -> float:
            return 1 / 0

        registry.register(fail_unexpected)

        result = registry.call("fail_unexpected", {})

        self.assertTrue(result["isError"])
        self.assertIn("ZeroDivisionError", result["content"][0]["text"])

    def test_format_tool_result_none_returns_empty_list(self) -> None:
        value = None

        content = format_tool_result(value)

        self.assertEqual(content, [])

    def test_format_tool_result_string_returns_text_block(self) -> None:
        value = "hello"

        content = format_tool_result(value)

        self.assertEqual(content, [{"type": "text", "text": "hello"}])

    def test_format_tool_result_dataclass_serializes_as_json(self) -> None:
        value = Point(3, 4)

        content = format_tool_result(value)

        self.assertEqual(json.loads(content[0]["text"]), {"x": 3, "y": 4})

    def test_format_tool_result_dict_with_enum_serializes_values(self) -> None:
        value = {"mode": Mode.SAFE}

        content = format_tool_result(value)

        self.assertEqual(json.loads(content[0]["text"]), {"mode": "safe"})


if __name__ == "__main__":
    unittest.main()
