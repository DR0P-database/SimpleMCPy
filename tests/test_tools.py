"""Unit tests for ToolRegistry, shallow coercion, and result serialization."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum
from functools import partial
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


class PlainIntEnum(Enum):
    ON = 1
    OFF = 0


class BoolEnum(Enum):
    YES = True
    NO = False


class NullableEnum(Enum):
    EMPTY = None
    SET = "set"


class AsyncCallable:
    async def __call__(self, x: int) -> int:
        return x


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

    def test_register_async_generator_and_async_callable_raise_error(self) -> None:
        registry = ToolRegistry()

        async def async_gen():
            yield 1

        async def async_base(a: int, b: int) -> int:
            return a + b

        cases = [
            ("agen", async_gen),
            ("acall", AsyncCallable()),
            ("apartial", partial(async_base, 1)),
        ]

        for name, target in cases:
            with self.subTest(name=name):
                with self.assertRaises(ToolRegistrationError):
                    registry.register(target, name=name)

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

    def test_call_prefers_exact_int_in_float_or_int_union(self) -> None:
        registry = ToolRegistry()
        big_int = 9007199254740993

        def echo(value: float | int) -> dict[str, object]:
            return {"type": type(value).__name__, "value": value}

        registry.register(echo)

        result = registry.call("echo", {"value": big_int})

        self.assertFalse(result["isError"])
        self.assertEqual(
            json.loads(result["content"][0]["text"]),
            {"type": "int", "value": big_int},
        )

    def test_call_float_overflow_raises_invalid_params(self) -> None:
        registry = ToolRegistry()

        def take_float(x: float) -> float:
            return x

        registry.register(take_float)

        with self.assertRaises(JSONRPCError) as ctx:
            registry.call("take_float", {"x": 10**400})

        self.assertEqual(ctx.exception.code, INVALID_PARAMS)

    def test_call_matches_enum_literal_from_wire_value(self) -> None:
        registry = ToolRegistry()

        def pick(mode: Literal[Mode.FAST]) -> dict[str, object]:
            return {"is_enum": isinstance(mode, Mode), "value": mode.value}

        registry.register(pick)

        result = registry.call("pick", {"mode": "fast"})

        self.assertFalse(result["isError"])
        self.assertEqual(
            json.loads(result["content"][0]["text"]),
            {"is_enum": True, "value": "fast"},
        )

    def test_call_accepts_null_for_nullable_literal_and_enum(self) -> None:
        registry = ToolRegistry()

        def pick_literal(choice: Literal["auto", None]) -> str:
            return "none" if choice is None else choice

        def pick_enum(state: NullableEnum) -> str:
            return state.name

        def pick_union(value: Literal["auto", None] | int) -> str:
            return "none" if value is None else str(value)

        registry.register(pick_literal)
        registry.register(pick_enum)
        registry.register(pick_union)

        res_lit = registry.call("pick_literal", {"choice": None})
        res_enum = registry.call("pick_enum", {"state": None})
        res_union = registry.call("pick_union", {"value": None})

        self.assertEqual(res_lit["content"], [{"type": "text", "text": "none"}])
        self.assertEqual(res_enum["content"], [{"type": "text", "text": "EMPTY"}])
        self.assertEqual(res_union["content"], [{"type": "text", "text": "none"}])

    def test_call_rejects_bool_for_plain_int_enum_but_allows_bool_enum(self) -> None:
        registry = ToolRegistry()

        def f_plain(state: PlainIntEnum) -> int:
            return state.value

        def f_bool_enum(flag: BoolEnum) -> bool:
            return flag.value

        registry.register(f_plain)
        registry.register(f_bool_enum)

        with self.assertRaises(JSONRPCError) as ctx:
            registry.call("f_plain", {"state": True})

        res = registry.call("f_bool_enum", {"flag": True})

        self.assertEqual(ctx.exception.code, INVALID_PARAMS)
        self.assertFalse(res["isError"])
        self.assertEqual(res["content"], [{"type": "text", "text": "true"}])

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

    def test_call_formatting_failure_returns_is_error_true_without_rerun(self) -> None:
        registry = ToolRegistry()
        invocations = 0

        def bad_result() -> dict[object, int]:
            nonlocal invocations
            invocations += 1
            return {("k",): 1}

        registry.register(bad_result)

        result = registry.call("bad_result", {})

        self.assertEqual(invocations, 1)
        self.assertTrue(result["isError"])
        self.assertIn("TypeError", result["content"][0]["text"])

    def test_call_non_finite_float_result_returns_is_error_true(self) -> None:
        registry = ToolRegistry()

        def return_inf() -> float:
            return float("inf")

        registry.register(return_inf)

        result = registry.call("return_inf", {})

        self.assertTrue(result["isError"])
        self.assertIn("ValueError", result["content"][0]["text"])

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
