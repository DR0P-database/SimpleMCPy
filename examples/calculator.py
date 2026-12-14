"""Example SimpleMCP server demonstrating a FastMCP-like API over stdio."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal

from simplemcp import SimpleMCP, ToolError

mcp = SimpleMCP(
    "calculator",
    version="0.1.0",
    instructions="Basic arithmetic and statistics tools.",
)


class Operation(StrEnum):
    ADD = "add"
    SUB = "sub"
    MUL = "mul"


@dataclass
class RangeInput:
    start: int
    end: int
    step: int = 1


@dataclass
class RangeStats:
    count: int
    total: int
    average: float


@mcp.tool
def add(a: int, b: int) -> int:
    """Add two integers together.

    Args:
        a: First integer operand.
        b: Second integer operand.
    """
    return a + b


@mcp.tool(name="calc", description="Perform a basic arithmetic operation")
def calculate(
    x: Annotated[float, "First operand"],
    y: Annotated[float, "Second operand"],
    op: Operation = Operation.ADD,
) -> float:
    match op:
        case Operation.ADD:
            return x + y
        case Operation.SUB:
            return x - y
        case Operation.MUL:
            return x * y


@mcp.tool
def divide(a: float, b: float) -> float:
    """Divide a by b."""
    if b == 0:
        raise ToolError("Division by zero is not allowed")
    return a / b


@mcp.tool
def range_stats(
    bounds: RangeInput,
    mode: Literal["inclusive", "exclusive"] = "exclusive",
) -> RangeStats:
    """Compute count, sum, and average for an integer range."""
    # Even if user code calls print(), SimpleMCP redirects stdout to stderr
    print(f"Computing stats for {bounds} ({mode})")
    stop = bounds.end + 1 if mode == "inclusive" else bounds.end
    values = list(range(bounds.start, stop, bounds.step))
    if not values:
        raise ToolError("Range produced no values")
    total = sum(values)
    return RangeStats(count=len(values), total=total, average=total / len(values))


if __name__ == "__main__":
    mcp.run()
