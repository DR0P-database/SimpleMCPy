"""Zero-dependency JSON Schema generator from Python 3.12+ type annotations."""

from __future__ import annotations

from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Mapping,
    MutableMapping,
    MutableSequence,
    MutableSet,
    Sequence,
    Set as AbstractSet,
)
import dataclasses
from enum import Enum
import inspect
import json
import re
import types
import typing
from typing import (
    Annotated,
    Any,
    Literal,
    NotRequired,
    Required,
    TypeAliasType,
    Union,
    get_args,
    get_origin,
    get_type_hints,
    is_typeddict,
)

from .exceptions import ToolRegistrationError

_READONLY_ORIGIN = getattr(typing, "ReadOnly", None)
_UNWRAP_ORIGINS = tuple(
    origin
    for origin in (Required, NotRequired, _READONLY_ORIGIN)
    if origin is not None
)

_SEQUENCE_ORIGINS = (list, Sequence, MutableSequence, Collection, Iterable)
_SET_ORIGINS = (set, frozenset, AbstractSet, MutableSet)
_MAPPING_ORIGINS = (dict, Mapping, MutableMapping)

_DOC_SECTION_HEADERS = frozenset(
    {
        "args",
        "arguments",
        "parameters",
        "params",
        "returns",
        "return",
        "raises",
        "yields",
        "examples",
        "example",
        "note",
        "notes",
    }
)
_ARGS_HEADERS = frozenset({"args", "arguments", "parameters", "params"})
_PARAM_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?:\([^)]*\))?\s*:\s*(.*)$")


def get_resolved_type_hints(obj: Any) -> dict[str, Any]:
    """Safely resolve type hints including Annotated metadata."""
    try:
        return get_type_hints(obj, include_extras=True)
    except Exception:
        return {}


def _primitive_json_type(value: Any) -> str | None:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    return None


def _common_enum_schema(values: list[Any]) -> dict[str, Any]:
    schema: dict[str, Any] = {"enum": values}
    if not values:
        return schema
    detected = {_primitive_json_type(v) for v in values}
    if len(detected) == 1:
        only_type = next(iter(detected))
        if only_type is not None:
            return {"type": only_type, "enum": values}
    return schema


def _json_default_value(value: Any) -> tuple[bool, Any]:
    """Convert a Python default value into a JSON-compatible value if possible."""
    if isinstance(value, Enum):
        value = value.value
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return False, None
    return True, value


def _typeddict_field_required(
    name: str,
    field_type: Any,
    base_required_keys: frozenset[str],
) -> bool:
    """Determine TypedDict field requirement, accounting for PEP 563 stringified annotations."""
    current = field_type
    while True:
        origin = get_origin(current)
        args = get_args(current)
        if origin is Required:
            return True
        if origin is NotRequired:
            return False
        if origin is Annotated or (origin is not None and origin is _READONLY_ORIGIN):
            if args:
                current = args[0]
                continue
        break
    return name in base_required_keys


def type_to_schema(
    annotation: Any,
    *,
    _seen: frozenset[Any] = frozenset(),
) -> dict[str, Any]:
    """Convert a Python type annotation into a JSON Schema dictionary."""
    if annotation is inspect.Parameter.empty or annotation is Any or annotation is object:
        return {}

    if annotation is None or annotation is types.NoneType:
        return {"type": "null"}

    if isinstance(annotation, TypeAliasType):
        if annotation in _seen:
            return {}
        return type_to_schema(annotation.__value__, _seen=_seen | {annotation})

    origin = get_origin(annotation)
    args = get_args(annotation)

    # Annotated[T, metadata...]
    if origin is Annotated:
        base_type, *metadata = args
        schema = dict(type_to_schema(base_type, _seen=_seen))
        for meta in metadata:
            if isinstance(meta, str) and "description" not in schema:
                schema["description"] = meta
            elif isinstance(meta, dict):
                schema.update(meta)
        return schema

    # Required / NotRequired / ReadOnly wrappers
    if origin in _UNWRAP_ORIGINS and args:
        return type_to_schema(args[0], _seen=_seen)

    # Primitives (check bool before int because bool subclasses int)
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is int:
        return {"type": "integer"}
    if annotation is float:
        return {"type": "number"}
    if annotation is str:
        return {"type": "string"}

    # Bare container classes
    if annotation in (list, tuple):
        return {"type": "array"}
    if annotation in (set, frozenset):
        return {"type": "array", "uniqueItems": True}
    if annotation is dict:
        return {"type": "object"}

    # Union / X | Y / Optional[X]
    if origin in (Union, types.UnionType):
        variants: list[dict[str, Any]] = []
        for item in args:
            variant = type_to_schema(item, _seen=_seen)
            if variant not in variants:
                variants.append(variant)
        if len(variants) == 1:
            return variants[0]
        return {"anyOf": variants}

    # Literal[...]
    if origin is Literal:
        return _common_enum_schema(list(args))

    # Enum / StrEnum / IntEnum
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return _common_enum_schema([member.value for member in annotation])

    # Parameterized tuple
    if origin is tuple:
        if not args:
            return {"type": "array"}
        if args == ((),):
            return {"type": "array", "maxItems": 0}
        if len(args) == 2 and args[1] is Ellipsis:
            item_schema = type_to_schema(args[0], _seen=_seen)
            return {"type": "array", "items": item_schema} if item_schema else {"type": "array"}
        return {
            "type": "array",
            "prefixItems": [type_to_schema(item, _seen=_seen) for item in args],
            "minItems": len(args),
            "maxItems": len(args),
        }

    # Parameterized set / frozenset
    if origin in _SET_ORIGINS:
        schema: dict[str, Any] = {"type": "array", "uniqueItems": True}
        if args:
            item_schema = type_to_schema(args[0], _seen=_seen)
            if item_schema:
                schema["items"] = item_schema
        return schema

    # Parameterized list / Sequence
    if origin in _SEQUENCE_ORIGINS:
        schema = {"type": "array"}
        if args:
            item_schema = type_to_schema(args[0], _seen=_seen)
            if item_schema:
                schema["items"] = item_schema
        return schema

    # Parameterized dict / Mapping
    if origin in _MAPPING_ORIGINS:
        schema = {"type": "object"}
        if len(args) == 2:
            value_schema = type_to_schema(args[1], _seen=_seen)
            if value_schema:
                schema["additionalProperties"] = value_schema
        return schema

    # TypedDict
    if is_typeddict(annotation):
        if annotation in _seen:
            return {"type": "object"}
        next_seen = _seen | {annotation}
        hints = get_resolved_type_hints(annotation)
        if not hints:
            hints = getattr(annotation, "__annotations__", {})
        required_keys: frozenset[str] = getattr(annotation, "__required_keys__", frozenset())
        properties = {
            name: type_to_schema(field_type, _seen=next_seen)
            for name, field_type in hints.items()
        }
        required = [
            name
            for name, field_type in hints.items()
            if _typeddict_field_required(name, field_type, required_keys)
        ]
        schema = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        return schema

    # dataclass
    if isinstance(annotation, type) and dataclasses.is_dataclass(annotation):
        if annotation in _seen:
            return {"type": "object"}
        next_seen = _seen | {annotation}
        hints = get_resolved_type_hints(annotation)
        properties = {}
        required = []
        for field in dataclasses.fields(annotation):
            if not field.init:
                continue
            field_type = hints.get(field.name, field.type)
            field_schema = dict(type_to_schema(field_type, _seen=next_seen))
            if (
                field.default is dataclasses.MISSING
                and field.default_factory is dataclasses.MISSING
            ):
                required.append(field.name)
            elif field.default is not dataclasses.MISSING:
                ok, default_val = _json_default_value(field.default)
                if ok:
                    field_schema["default"] = default_val
            properties[field.name] = field_schema
        schema = {"type": "object", "properties": properties}
        if required:
            schema["required"] = required
        return schema

    # Fallback for unsupported / custom types
    return {}


def parse_docstring(doc: str | None) -> tuple[str, dict[str, str]]:
    """Extract function summary and optional Google-style Args parameter descriptions."""
    if not doc:
        return "", {}

    cleaned = inspect.cleandoc(doc)
    lines = cleaned.splitlines()

    summary_lines: list[str] = []
    param_docs: dict[str, str] = {}

    in_args = False
    in_other_section = False
    current_param: str | None = None
    current_indent = 0

    for line in lines:
        stripped = line.strip()
        lower = stripped.rstrip(":").lower()

        if stripped.endswith(":") and lower in _DOC_SECTION_HEADERS and not line.startswith(" "):
            in_args = lower in _ARGS_HEADERS
            in_other_section = not in_args
            current_param = None
            continue

        if in_args:
            if not stripped:
                continue
            indent = len(line) - len(line.lstrip())
            match = _PARAM_LINE_RE.match(stripped)
            if match and (current_param is None or indent <= current_indent):
                current_param = match.group(1)
                current_indent = indent
                param_docs[current_param] = match.group(2).strip()
            elif current_param is not None:
                prev = param_docs[current_param]
                param_docs[current_param] = f"{prev} {stripped}".strip()
        elif not in_other_section:
            summary_lines.append(line)

    summary = "\n".join(summary_lines).strip()
    return summary, param_docs


def build_input_schema(fn: Callable[..., Any]) -> dict[str, Any]:
    """Build an MCP tool inputSchema from a Python callable."""
    signature = inspect.signature(fn)
    hints = get_resolved_type_hints(fn)
    _, param_docs = parse_docstring(inspect.getdoc(fn))

    properties: dict[str, Any] = {}
    required: list[str] = []
    accepts_kwargs = False

    for name, param in signature.parameters.items():
        if param.kind is inspect.Parameter.POSITIONAL_ONLY:
            raise ToolRegistrationError(
                f"Tool '{fn.__name__}': positional-only parameter '{name}' is not supported by MCP"
            )
        if param.kind is inspect.Parameter.VAR_POSITIONAL:
            raise ToolRegistrationError(
                f"Tool '{fn.__name__}': variadic '*{name}' is not supported by MCP"
            )
        if param.kind is inspect.Parameter.VAR_KEYWORD:
            accepts_kwargs = True
            continue

        annotation = hints.get(name, param.annotation)
        prop_schema = dict(type_to_schema(annotation))

        if "description" not in prop_schema and name in param_docs and param_docs[name]:
            prop_schema["description"] = param_docs[name]

        if param.default is inspect.Parameter.empty:
            required.append(name)
        else:
            ok, default_val = _json_default_value(param.default)
            if ok:
                prop_schema["default"] = default_val

        properties[name] = prop_schema

    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": accepts_kwargs,
    }
    if required:
        schema["required"] = required
    return schema
