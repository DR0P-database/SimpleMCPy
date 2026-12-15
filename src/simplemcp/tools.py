"""Tool registration, shallow argument validation/coercion, and result formatting."""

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
from dataclasses import dataclass
from enum import Enum
import inspect
import json
import math
import types
from typing import (
    Annotated,
    Any,
    Literal,
    TypeAliasType,
    Union,
    get_args,
    get_origin,
    is_typeddict,
)

from .exceptions import (
    JSONRPCError,
    ToolError,
    ToolRegistrationError,
    ToolValidationError,
)
from .jsonrpc import INVALID_PARAMS
from .schema import (
    build_input_schema,
    get_resolved_type_hints,
    parse_docstring,
    unwrap_callable_target,
)

_SEQUENCE_ORIGINS = (list, Sequence, MutableSequence, Collection, Iterable)
_SET_ORIGINS = (set, AbstractSet, MutableSet)
_MAPPING_ORIGINS = (dict, Mapping, MutableMapping)


@dataclass(slots=True, frozen=True)
class ParamSpec:
    """Precomputed parameter metadata for fast per-call validation."""

    name: str
    annotation: Any
    required: bool


def _unwrap_annotation(annotation: Any) -> Any:
    """Unwrap Annotated and TypeAliasType layers."""
    seen: set[Any] = set()
    while True:
        if isinstance(annotation, TypeAliasType):
            if annotation in seen:
                return Any
            seen.add(annotation)
            annotation = annotation.__value__
            continue
        if get_origin(annotation) is Annotated:
            annotation = get_args(annotation)[0]
            continue
        return annotation


def coerce_argument(
    value: Any,
    annotation: Any,
    param_name: str,
    *,
    allow_str_cast: bool = True,
    allow_numeric_widening: bool = True,
) -> Any:
    """Validate and minimally coerce a top-level tool argument without recursing into nested structures."""
    target = _unwrap_annotation(annotation)

    if target is inspect.Parameter.empty or target is Any or target is object:
        return value

    if target is None or target is types.NoneType:
        if value is None:
            return None
        raise ToolValidationError(f"Argument '{param_name}' must be null")

    origin = get_origin(target)
    args = get_args(target)

    # Union / Optional (X | Y)
    if origin in (Union, types.UnionType):
        if value is None and any(a is types.NoneType or a is None for a in args):
            return None
        # Pass 1: exact type match (no string cast, no int -> float widening)
        for variant in args:
            try:
                return coerce_argument(
                    value,
                    variant,
                    param_name,
                    allow_str_cast=False,
                    allow_numeric_widening=False,
                )
            except ToolValidationError:
                continue
        # Pass 2: allow numeric widening (int -> float) without string cast
        if allow_numeric_widening:
            for variant in args:
                try:
                    return coerce_argument(
                        value,
                        variant,
                        param_name,
                        allow_str_cast=False,
                        allow_numeric_widening=True,
                    )
                except ToolValidationError:
                    continue
        # Pass 3: allow string cast
        if allow_str_cast:
            for variant in args:
                try:
                    return coerce_argument(
                        value,
                        variant,
                        param_name,
                        allow_str_cast=True,
                        allow_numeric_widening=allow_numeric_widening,
                    )
                except ToolValidationError:
                    continue
        raise ToolValidationError(
            f"Argument '{param_name}' has invalid value {value!r} for expected union type"
        )

    # Literal[...] (checked before general null rejection to support Literal[..., None])
    if origin is Literal:
        for allowed in args:
            if isinstance(allowed, Enum):
                if value is allowed:
                    return allowed
                if type(value) is type(allowed.value) and value == allowed.value:
                    return allowed
            elif type(value) is type(allowed) and value == allowed:
                return value
        raise ToolValidationError(
            f"Argument '{param_name}' must be one of {list(args)!r}, got {value!r}"
        )

    # Enum / StrEnum / IntEnum (checked before general null rejection to support None-valued members)
    if isinstance(target, type) and issubclass(target, Enum):
        if isinstance(value, target):
            return value
        if isinstance(value, bool):
            for member in target:
                if isinstance(member.value, bool) and member.value is value:
                    return member
            raise ToolValidationError(
                f"Argument '{param_name}' must be a valid {target.__name__}, got boolean"
            )
        try:
            return target(value)
        except (ValueError, TypeError) as exc:
            allowed_values = [m.value for m in target]
            raise ToolValidationError(
                f"Argument '{param_name}' must be one of {allowed_values!r}, got {value!r}"
            ) from exc

    if value is None:
        raise ToolValidationError(f"Argument '{param_name}' cannot be null")

    # bool (must be checked before int!)
    if target is bool:
        if isinstance(value, bool):
            return value
        raise ToolValidationError(
            f"Argument '{param_name}' must be a boolean, got {type(value).__name__}"
        )

    # int
    if target is int:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if allow_str_cast and isinstance(value, str):
            stripped = value.strip()
            if stripped:
                try:
                    return int(stripped, 10)
                except ValueError:
                    pass
        raise ToolValidationError(
            f"Argument '{param_name}' must be an integer, got {type(value).__name__}"
        )

    # float
    if target is float:
        if isinstance(value, float):
            if math.isfinite(value):
                return value
            raise ToolValidationError(f"Argument '{param_name}' must be a finite number")
        if allow_numeric_widening and isinstance(value, int) and not isinstance(value, bool):
            try:
                converted = float(value)
            except OverflowError as exc:
                raise ToolValidationError(
                    f"Argument '{param_name}' overflows float range"
                ) from exc
            if math.isfinite(converted):
                return converted
            raise ToolValidationError(f"Argument '{param_name}' must be a finite number")
        if allow_str_cast and isinstance(value, str):
            stripped = value.strip()
            if stripped:
                try:
                    parsed = float(stripped)
                    if math.isfinite(parsed):
                        return parsed
                except ValueError:
                    pass
        raise ToolValidationError(
            f"Argument '{param_name}' must be a number, got {type(value).__name__}"
        )

    # str
    if target is str:
        if isinstance(value, str):
            return value
        raise ToolValidationError(
            f"Argument '{param_name}' must be a string, got {type(value).__name__}"
        )

    # Shallow container checks (no recursive element coercion)
    if target is list or origin in _SEQUENCE_ORIGINS:
        if isinstance(value, list):
            return value
        raise ToolValidationError(
            f"Argument '{param_name}' must be a list, got {type(value).__name__}"
        )

    if target is tuple or origin is tuple:
        if isinstance(value, (list, tuple)):
            return tuple(value)
        raise ToolValidationError(
            f"Argument '{param_name}' must be an array, got {type(value).__name__}"
        )

    if target is set or origin in _SET_ORIGINS:
        if isinstance(value, (list, set)):
            try:
                return set(value)
            except TypeError as exc:
                raise ToolValidationError(
                    f"Argument '{param_name}' contains unhashable items"
                ) from exc
        raise ToolValidationError(
            f"Argument '{param_name}' must be an array, got {type(value).__name__}"
        )

    if target is frozenset or origin is frozenset:
        if isinstance(value, (list, set, frozenset)):
            try:
                return frozenset(value)
            except TypeError as exc:
                raise ToolValidationError(
                    f"Argument '{param_name}' contains unhashable items"
                ) from exc
        raise ToolValidationError(
            f"Argument '{param_name}' must be an array, got {type(value).__name__}"
        )

    # dict / Mapping / TypedDict (shallow check only)
    if target is dict or origin in _MAPPING_ORIGINS or is_typeddict(target):
        if isinstance(value, dict):
            return value
        raise ToolValidationError(
            f"Argument '{param_name}' must be an object, got {type(value).__name__}"
        )

    # dataclass (shallow instantiation at top level only)
    if isinstance(target, type) and dataclasses.is_dataclass(target):
        if isinstance(value, target):
            return value
        if not isinstance(value, dict):
            raise ToolValidationError(
                f"Argument '{param_name}' must be an object for {target.__name__}, "
                f"got {type(value).__name__}"
            )
        try:
            return target(**value)
        except TypeError as exc:
            raise ToolValidationError(
                f"Argument '{param_name}' is invalid for {target.__name__}: {exc}"
            ) from exc

    return value


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    if isinstance(obj, (set, frozenset)):
        return list(obj)
    return str(obj)


def format_tool_result(value: Any) -> list[dict[str, str]]:
    """Serialize a Python return value into MCP TextContent blocks."""
    if value is None:
        return []
    if isinstance(value, str):
        return [{"type": "text", "text": value}]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        text = json.dumps(
            dataclasses.asdict(value),
            ensure_ascii=False,
            default=_json_default,
            allow_nan=False,
        )
        return [{"type": "text", "text": text}]
    if isinstance(value, (dict, list, tuple, set, frozenset, int, float, bool, Enum)):
        text = json.dumps(
            value,
            ensure_ascii=False,
            default=_json_default,
            allow_nan=False,
        )
        return [{"type": "text", "text": text}]
    return [{"type": "text", "text": str(value)}]


@dataclass(slots=True, frozen=True)
class Tool:
    """Registered MCP tool descriptor and invoker."""

    name: str
    description: str
    fn: Callable[..., Any]
    input_schema: dict[str, Any]
    parameters: tuple[ParamSpec, ...]
    accepts_kwargs: bool

    def to_mcp_dict(self) -> dict[str, Any]:
        """Serialize tool metadata for MCP `tools/list`."""
        data: dict[str, Any] = {
            "name": self.name,
            "inputSchema": self.input_schema,
        }
        if self.description:
            data["description"] = self.description
        return data

    def validate_arguments(self, raw_arguments: dict[str, Any] | None) -> dict[str, Any]:
        """Validate and shallow-coerce incoming tool arguments."""
        if raw_arguments is None:
            args_dict: dict[str, Any] = {}
        elif isinstance(raw_arguments, dict):
            args_dict = raw_arguments
        else:
            raise ToolValidationError("Tool arguments must be a JSON object")

        known_names = {p.name for p in self.parameters}
        if not self.accepts_kwargs:
            unknown = sorted(set(args_dict) - known_names)
            if unknown:
                raise ToolValidationError(
                    f"Unexpected argument(s) for tool '{self.name}': {', '.join(unknown)}"
                )

        bound: dict[str, Any] = {}
        for param in self.parameters:
            if param.name in args_dict:
                bound[param.name] = coerce_argument(
                    args_dict[param.name],
                    param.annotation,
                    param.name,
                )
            elif param.required:
                raise ToolValidationError(
                    f"Missing required argument '{param.name}' for tool '{self.name}'"
                )

        if self.accepts_kwargs:
            for key, val in args_dict.items():
                if key not in known_names:
                    bound[key] = val

        return bound


def _is_async_callable(fn: Any) -> bool:
    if inspect.iscoroutinefunction(fn) or inspect.isasyncgenfunction(fn):
        return True
    target = unwrap_callable_target(fn)
    return inspect.iscoroutinefunction(target) or inspect.isasyncgenfunction(target)


class ToolRegistry:
    """In-memory registry for MCP tools."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(
        self,
        fn: Callable[..., Any],
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> Tool:
        """Inspect and register a synchronous Python callable as an MCP tool."""
        if not callable(fn):
            raise ToolRegistrationError("Tool target must be callable")
        if _is_async_callable(fn):
            label = name or getattr(fn, "__name__", repr(fn))
            raise ToolRegistrationError(
                f"Tool '{label}': async callables are not supported in synchronous SimpleMCP"
            )

        tool_name = name if name is not None else getattr(fn, "__name__", "")
        if not isinstance(tool_name, str) or not tool_name.strip():
            raise ToolRegistrationError("Tool name must be a non-empty string")
        if tool_name in self._tools:
            raise ToolRegistrationError(f"Tool '{tool_name}' is already registered")

        input_schema = build_input_schema(fn)
        summary, _ = parse_docstring(inspect.getdoc(fn))
        tool_description = description if description is not None else summary

        signature = inspect.signature(fn)
        hints = get_resolved_type_hints(fn)
        params: list[ParamSpec] = []
        accepts_kwargs = False

        for param_name, param in signature.parameters.items():
            if param.kind is inspect.Parameter.VAR_KEYWORD:
                accepts_kwargs = True
                continue
            params.append(
                ParamSpec(
                    name=param_name,
                    annotation=hints.get(param_name, param.annotation),
                    required=param.default is inspect.Parameter.empty,
                )
            )

        tool = Tool(
            name=tool_name,
            description=tool_description,
            fn=fn,
            input_schema=input_schema,
            parameters=tuple(params),
            accepts_kwargs=accepts_kwargs,
        )
        self._tools[tool_name] = tool
        return tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list_tools(self) -> list[dict[str, Any]]:
        return [tool.to_mcp_dict() for tool in self._tools.values()]

    def call(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        """Validate arguments and execute a registered tool."""
        tool = self._tools.get(name)
        if tool is None:
            raise JSONRPCError(INVALID_PARAMS, f"Unknown tool: '{name}'")

        try:
            bound_args = tool.validate_arguments(arguments)
        except ToolValidationError as exc:
            return {
                "content": [{"type": "text", "text": str(exc)}],
                "isError": True,
            }

        try:
            result = tool.fn(**bound_args)
            content = format_tool_result(result)
        except ToolError as exc:
            return {
                "content": [{"type": "text", "text": str(exc)}],
                "isError": True,
            }
        except Exception as exc:
            return {
                "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                "isError": True,
            }

        return {
            "content": content,
            "isError": False,
        }
