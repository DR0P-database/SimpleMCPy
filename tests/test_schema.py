"""Unit tests for Python type-hint -> JSON Schema conversion."""

from __future__ import annotations

from dataclasses import InitVar, dataclass, field
from enum import Enum, IntEnum, StrEnum
from functools import partial
import json
from typing import Annotated, Any, Literal, NotRequired, Optional, Required, Tuple, TypedDict
import unittest

from simplemcp.exceptions import ToolRegistrationError
from simplemcp.schema import build_input_schema, parse_docstring, type_to_schema


class Color(StrEnum):
    RED = "red"
    GREEN = "green"


class Priority(IntEnum):
    LOW = 1
    HIGH = 2


class PlainColor(Enum):
    RED = "red"
    BLUE = "blue"


class MixedEnum(Enum):
    ONE = 1
    TWO = "two"


class UserDict(TypedDict):
    name: str
    age: NotRequired[int]


class PartialDict(TypedDict, total=False):
    id: Required[int]
    note: str


@dataclass
class Address:
    city: str
    zip_code: str = "00000"
    tags: list[str] = field(default_factory=list)


@dataclass
class RecursiveNode:
    value: int
    child: RecursiveNode | None = None


@dataclass
class WithInitVar:
    value: int
    token: InitVar[str]
    optional_flag: InitVar[bool] = False


@dataclass(init=False)
class CustomInitDataclass:
    required_by_init: int = 5
    optional_by_init: str

    def __init__(self, required_by_init: int, optional_by_init: str = "abc") -> None:
        self.required_by_init = required_by_init
        self.optional_by_init = optional_by_init


class CallableAdder:
    def __call__(self, left: int, right: int = 1) -> int:
        """Add two integers."""
        return left + right


type UserId = int | str


class TestSchema(unittest.TestCase):
    def test_primitive_and_any_types(self) -> None:
        cases = [
            (str, {"type": "string"}),
            (int, {"type": "integer"}),
            (float, {"type": "number"}),
            (bool, {"type": "boolean"}),
            (None, {"type": "null"}),
            (type(None), {"type": "null"}),
            (Any, {}),
        ]

        for annotation, expected in cases:
            with self.subTest(annotation=annotation):
                schema = type_to_schema(annotation)

                self.assertEqual(schema, expected)

    def test_list_schemas(self) -> None:
        cases = [
            (list, {"type": "array"}),
            (list[int], {"type": "array", "items": {"type": "integer"}}),
        ]

        for annotation, expected in cases:
            with self.subTest(annotation=annotation):
                schema = type_to_schema(annotation)

                self.assertEqual(schema, expected)

    def test_set_schema_marks_unique_items(self) -> None:
        annotation = set[str]

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {"type": "array", "uniqueItems": True, "items": {"type": "string"}},
        )

    def test_variadic_tuple_schema(self) -> None:
        annotation = tuple[int, ...]

        schema = type_to_schema(annotation)

        self.assertEqual(schema, {"type": "array", "items": {"type": "integer"}})

    def test_fixed_tuple_schema(self) -> None:
        annotation = tuple[str, int]

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {
                "type": "array",
                "prefixItems": [{"type": "string"}, {"type": "integer"}],
                "minItems": 2,
                "maxItems": 2,
            },
        )

    def test_empty_tuple_and_bare_typing_tuple_schemas(self) -> None:
        cases = [
            (tuple[()], {"type": "array", "maxItems": 0}),
            (Tuple[()], {"type": "array", "maxItems": 0}),
            (Tuple, {"type": "array"}),
        ]

        for annotation, expected in cases:
            with self.subTest(annotation=annotation):
                schema = type_to_schema(annotation)

                self.assertEqual(schema, expected)

    def test_dict_schema_with_value_type(self) -> None:
        annotation = dict[str, float]

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {"type": "object", "additionalProperties": {"type": "number"}},
        )

    def test_optional_and_union_schemas(self) -> None:
        cases = [
            (Optional[str], {"anyOf": [{"type": "string"}, {"type": "null"}]}),
            (int | str, {"anyOf": [{"type": "integer"}, {"type": "string"}]}),
        ]

        for annotation, expected in cases:
            with self.subTest(annotation=annotation):
                schema = type_to_schema(annotation)

                self.assertEqual(schema, expected)

    def test_type_alias_schema(self) -> None:
        annotation = UserId

        schema = type_to_schema(annotation)

        self.assertEqual(schema, {"anyOf": [{"type": "integer"}, {"type": "string"}]})

    def test_literal_schemas(self) -> None:
        cases = [
            (Literal["a", "b"], {"type": "string", "enum": ["a", "b"]}),
            (Literal[1, True], {"enum": [1, True]}),
            (Literal[PlainColor.RED, PlainColor.BLUE], {"type": "string", "enum": ["red", "blue"]}),
            (Literal[b"raw"], {}),
        ]

        for annotation, expected in cases:
            with self.subTest(annotation=annotation):
                schema = type_to_schema(annotation)

                self.assertEqual(schema, expected)
                json.dumps(schema, allow_nan=False)

    def test_enum_schemas(self) -> None:
        cases = [
            (Color, {"type": "string", "enum": ["red", "green"]}),
            (Priority, {"type": "integer", "enum": [1, 2]}),
            (MixedEnum, {"enum": [1, "two"]}),
        ]

        for annotation, expected in cases:
            with self.subTest(annotation=annotation):
                schema = type_to_schema(annotation)

                self.assertEqual(schema, expected)

    def test_annotated_extracts_description_and_metadata(self) -> None:
        annotation = Annotated[int, "Age in years", {"minimum": 0}]

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {"type": "integer", "description": "Age in years", "minimum": 0},
        )

    def test_typeddict_with_not_required(self) -> None:
        annotation = UserDict

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "age": {"type": "integer"},
                },
                "required": ["name"],
            },
        )

    def test_typeddict_total_false_with_required(self) -> None:
        annotation = PartialDict

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "note": {"type": "string"},
                },
                "required": ["id"],
            },
        )

    def test_dataclass_schema_with_defaults(self) -> None:
        annotation = Address

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {
                "type": "object",
                "properties": {
                    "city": {"type": "string"},
                    "zip_code": {"type": "string", "default": "00000"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["city"],
            },
        )

    def test_recursive_dataclass_terminates_cleanly(self) -> None:
        annotation = RecursiveNode

        schema = type_to_schema(annotation)

        self.assertEqual(schema["type"], "object")
        self.assertEqual(schema["required"], ["value"])
        self.assertEqual(
            schema["properties"]["child"],
            {"anyOf": [{"type": "object"}, {"type": "null"}], "default": None},
        )

    def test_dataclass_includes_initvar_parameters(self) -> None:
        annotation = WithInitVar

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {
                "type": "object",
                "properties": {
                    "value": {"type": "integer"},
                    "token": {"type": "string"},
                    "optional_flag": {"type": "boolean", "default": False},
                },
                "required": ["value", "token"],
            },
        )

    def test_dataclass_custom_init_uses_constructor_defaults(self) -> None:
        annotation = CustomInitDataclass

        schema = type_to_schema(annotation)

        self.assertEqual(
            schema,
            {
                "type": "object",
                "properties": {
                    "required_by_init": {"type": "integer"},
                    "optional_by_init": {"type": "string", "default": "abc"},
                },
                "required": ["required_by_init"],
            },
        )

    def test_build_input_schema_omits_non_finite_float_default(self) -> None:
        def fn(limit: float = float("inf")) -> float:
            return limit

        schema = build_input_schema(fn)

        self.assertNotIn("default", schema["properties"]["limit"])
        json.dumps(schema, allow_nan=False)

    def test_build_input_schema_resolves_callable_instance_and_partial(self) -> None:
        adder = CallableAdder()
        bound = partial(adder, left=10)

        instance_schema = build_input_schema(adder)
        partial_schema = build_input_schema(bound)

        self.assertEqual(instance_schema["properties"]["left"], {"type": "integer"})
        self.assertEqual(instance_schema["required"], ["left"])
        self.assertEqual(partial_schema["properties"]["right"], {"type": "integer", "default": 1})

    def test_parse_docstring_extracts_summary_and_multiline_args(self) -> None:
        doc = """Compute something useful.

        Args:
            a: Description for a.
            b (str): Description for b
                continued on next line.

        Returns:
            Formatted result.
        """

        summary, param_docs = parse_docstring(doc)

        self.assertEqual(summary, "Compute something useful.")
        self.assertEqual(param_docs["a"], "Description for a.")
        self.assertEqual(param_docs["b"], "Description for b continued on next line.")

    def test_build_input_schema_prefers_annotated_over_docstring(self) -> None:
        def fn(
            a: Annotated[int, "Annotated wins"],
            b: str,
            c: Color = Color.RED,
        ) -> str:
            """Compute something useful.

            Args:
                a: Docstring description for a.
                b: Docstring description for b.
                c: Color choice.
            """
            return f"{a}-{b}-{c}"

        schema = build_input_schema(fn)

        self.assertEqual(schema["properties"]["a"]["description"], "Annotated wins")
        self.assertEqual(schema["properties"]["b"]["description"], "Docstring description for b.")
        self.assertEqual(schema["properties"]["c"]["default"], "red")
        self.assertEqual(schema["required"], ["a", "b"])
        self.assertFalse(schema["additionalProperties"])

    def test_build_input_schema_sets_additional_properties_for_kwargs(self) -> None:
        def fn(x: int, **extra: Any) -> dict[str, Any]:
            return {"x": x, **extra}

        schema = build_input_schema(fn)

        self.assertTrue(schema["additionalProperties"])
        self.assertEqual(schema["required"], ["x"])

    def test_build_input_schema_rejects_varargs(self) -> None:
        def with_varargs(*args: int) -> int:
            return sum(args)

        with self.assertRaises(ToolRegistrationError):
            build_input_schema(with_varargs)

    def test_build_input_schema_rejects_positional_only(self) -> None:
        def with_posonly(x: int, /) -> int:
            return x

        with self.assertRaises(ToolRegistrationError):
            build_input_schema(with_posonly)


if __name__ == "__main__":
    unittest.main()
