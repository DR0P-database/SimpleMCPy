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
- **Синхронный `stdio`-транспорт** (newline-delimited JSON-RPC 2.0, строгий UTF-8) с защитой `stdout` (перенаправление `print()` в `stderr` по умолчанию).
- **Автогенерация JSON Schema** из аннотаций типов Python: примитивы, `list`/`set`/`tuple`/`dict`, `Optional`/`Union`, `Literal`, `Enum`/`StrEnum`/`IntEnum`, `TypedDict`, `dataclass` (вкл. `InitVar`), `Annotated`, `type`-алиасы, плюс описания параметров из `Annotated` и Google-style docstring (`Args:`).
- **Минимальная неглубокая валидация и каст аргументов** верхнего уровня с разделением ошибок протокола (`-32602`) и ошибок выполнения инструмента (`isError: true`).
- **Согласование версии MCP** (`2025-11-25`, `2025-06-18`, `2024-11-05`), `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`.
- **Логирование без зависимостей** через стандартный `logging.getLogger(__name__)` (`NullHandler` на `simplemcp` в `__init__.py`, опциональный файл по `SIMPLEMCP_LOG_FILE` / `SIMPLEMCP_LOG_LEVEL` и передача своего `SimpleMCP(..., logger=...)`).

---

## Чем отличается от оригинального FastMCP / MCP Python SDK

| Возможность | SimpleMCP | Оригинальный FastMCP / `mcp` SDK |
| --- | --- | --- |
| Внешние зависимости | **0** (только Python 3.12+ stdlib) | Pydantic v2, AnyIO, Starlette, Uvicorn, httpx и др. |
| Модель выполнения | Только синхронная (`def`) | `async`/`await` и конкурентная обработка |
| Транспорты | Только `stdio` | `stdio`, Streamable HTTP, SSE |
| MCP-примитивы | Только **Tools** (`@mcp.tool`) | **Tools**, **Resources** (URI-шаблоны, подписки), **Prompts** |
| Схемы и валидация | Свой генератор JSON Schema + неглубокая проверка верхнего уровня | Полный Pydantic v2 (глубокая валидация вложенных моделей и кастомных типов) |
| Типы контента в ответах | Только `TextContent` (текст / JSON-строка) | `TextContent`, `Image`, `Audio`, `EmbeddedResource`, `structuredContent` + `outputSchema` |
| Клиентская часть | Нет (только сервер) | Есть (`ClientSession`, клиентские транспорты) |

### Чего сознательно нет в SimpleMCP (но есть в оригинале)

- **`Resources` и `Prompts`** (`resources/*`, `prompts/*`, подписки на обновления ресурсов).
- **Объект `Context`** для хендлеров (отправка логов клиенту `notifications/message`, прогресс `notifications/progress`, sampling, elicitation, доступ к метаданным сессии).
- **Медиа и структурированный вывод** (`ImageContent`, `AudioContent`, `structuredContent`, `outputSchema`).
- **Сетевые транспорты и безопасность**: нет Streamable HTTP / SSE, OAuth / auth middleware, rate-limiting и лимитов размера сообщений.
- **Прочие расширения протокола**: нет JSON-RPC batching (`2025-03-26`), курсорной пагинации, динамических `notifications/*/list_changed` и `roots`.

**Когда подходит SimpleMCP:** локальные `stdio`-инструменты для Antigravity, Claude Desktop, Cursor и внутренних скриптов, где нужны мгновенный старт, ноль зависимостей и компактная кодовая база, которую легко прочитать целиком. Для сетевых, асинхронных серверов, `Resources`/`Prompts` и сложной вложенной валидации лучше брать официальный `mcp` / `FastMCP`.

---

## Тестирование и отладка с логированием

### 1. Запуск автотестов

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

### 2. Ручной CLI-прогон с записью лога в файл

Переменные окружения `SIMPLEMCP_LOG_FILE` и `SIMPLEMCP_LOG_LEVEL` (`INFO` по умолчанию, `DEBUG` — полный JSON-RPC трафик `<<`/`>>`) подключают `FileHandler` автоматически при импорте `simplemcp`, не засоряя `stdout`:

```bash
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"cli","version":"1.0"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"add","arguments":{"a":10,"b":32}}}' \
  | SIMPLEMCP_LOG_LEVEL=DEBUG SIMPLEMCP_LOG_FILE=/tmp/simplemcp.log PYTHONPATH=src python3 examples/calculator.py

cat /tmp/simplemcp.log
```

В `stdout` выведутся только чистые однострочные JSON-RPC ответы, а в `/tmp/simplemcp.log` — полная трассировка:

### 3. Использование своего логгера и стандартного `logging`

Модули библиотеки используют дочерний `logging.getLogger(__name__)` (`simplemcp.server`) с `NullHandler` на `simplemcp`, поэтому логи не мешают корневому логгеру приложения и легко перехватываются в коде или тестах:

```python
import logging
from simplemcp import SimpleMCP

# Вариант 1: настроить пакетный логгер стандартно
logging.getLogger("simplemcp").setLevel(logging.DEBUG)

# Вариант 2: передать свой логгер в сервер
mcp = SimpleMCP("calculator", logger=logging.getLogger("my_app.mcp"))
```

Для визуальной отладки в браузере также можно использовать внешний MCP Inspector (без добавления зависимостей в проект):

```bash
PYTHONPATH=src npx @modelcontextprotocol/inspector python3 examples/calculator.py
```
