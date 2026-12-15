# SimpleMCP

Ультра-лёгкий синхронный MCP-сервер на чистом Python 3.12+ **без единой внешней зависимости** с API в стиле FastMCP поверх `stdio`.

## Быстрый старт

```python
from enum import StrEnum
from typing import Annotated
from simplemcp import SimpleMCP, ToolError

mcp = SimpleMCP("calculator", version="0.1.0", instructions="Basic arithmetic tools")


class Operation(StrEnum):
    ADD = "add"
    SUB = "sub"


@mcp.tool
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


@mcp.tool(name="calc", description="Perform an arithmetic operation")
def calculate(
    x: Annotated[float, "First operand"],
    y: Annotated[float, "Second operand"],
    op: Operation = Operation.ADD,
) -> float:
    return x + y if op is Operation.ADD else x - y


@mcp.tool
def divide(a: float, b: float) -> float:
    """Divide a by b."""
    if b == 0:
        raise ToolError("Division by zero is not allowed")
    return a / b


if __name__ == "__main__":
    mcp.run()
```

## Возможности

- **Ноль внешних зависимостей** — только стандартная библиотека Python 3.12+ (включая `unittest` для тестов).
- **Синхронный `stdio`-транспорт** (newline-delimited JSON-RPC 2.0) с защитой `stdout` (перенаправление `print()` в `stderr` по умолчанию).
- **Автогенерация JSON Schema** из аннотаций типов Python: примитивы, `list`/`set`/`tuple`/`dict`, `Optional`/`Union`, `Literal`, `Enum`/`StrEnum`/`IntEnum`, `TypedDict`, `dataclass`, `Annotated`, плюс описания параметров из `Annotated` и Google-style docstring (`Args:`).
- **Минимальная неглубокая валидация и каст аргументов** верхнего уровня с разделением ошибок протокола (`-32602`) и ошибок выполнения инструмента (`isError: true`).
- **Согласование версии MCP** (`2025-11-25`, `2025-06-18`, `2024-11-05`), `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`.
- **Логирование без зависимостей** через `logging.getLogger("simplemcp")` (по умолчанию `NullHandler`; включается через `mcp.run(log_level=..., log_file=...)` или переменные окружения `SIMPLEMCP_LOG_LEVEL` / `SIMPLEMCP_LOG_FILE`).

## Логирование и отладка

Самый удобный способ отладки внутри MCP-клиента (Antigravity, Claude Desktop, Cursor) — включить лог-файл через `env` в `mcp_config.json`, не меняя код сервера:

```json
{
  "mcpServers": {
    "simplemcp-calculator": {
      "command": "python3",
      "args": ["/path/to/SimpleMCP/examples/calculator.py"],
      "env": {
        "PYTHONPATH": "/path/to/SimpleMCP/src",
        "SIMPLEMCP_LOG_LEVEL": "DEBUG",
        "SIMPLEMCP_LOG_FILE": "/tmp/simplemcp.log"
      }
    }
  }
}
```

И смотреть поток событий в отдельном терминале через `tail -f /tmp/simplemcp.log` (`INFO` пишет старт/стоп, `initialize` и время выполнения каждого тула без сырых payload; `DEBUG` добавляет полный JSON-RPC трафик `<<`/`>>`).

Также можно настроить логи из кода:
```python
mcp.run(log_level="DEBUG", log_file="/tmp/simplemcp.log")
```
или стандартно через `logging.getLogger("simplemcp")`.

## Проверка и тесты

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Ручной запуск примера:

```bash
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"cli","version":"1.0"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"add","arguments":{"a":10,"b":32}}}' \
  | PYTHONPATH=src python3 examples/calculator.py
```
