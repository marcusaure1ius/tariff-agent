"""Provider contract. Provider text and credentials never belong to a diagnostic."""

import json
import secrets
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from .public_http import RemoteFailure, parse, post_json, safe_url

ERRORS = {
    "address": "Нужен доступный адрес HTTPS без логина, параметров и локальных адресов сети.",
    "key": "Поставщик отклонил ключ или доступ к модели. Проверьте права.",
    "quota": "Исчерпан лимит поставщика. Попробуйте позже.",
    "network": "Поставщик недоступен. Проверьте соединение и сертификат.",
    "missing": "Путь к API или имя модели не найдены.",
    "capabilities": "Модель не приняла формат запроса. Проверьте вызов функций и схему ответа.",
    "format": "Получен ответ в неподдерживаемом формате.",
    "tool": "Модель не выполнила контрольный вызов инструмента.",
    "structure": "Ответ модели не прошёл проверку JSON-схемы.",
    "size": "Размер запроса или ответа превысил лимит.",
    "budget": "Лимита токенов недостаточно. Локальный поиск доступен.",
    "disabled": "Подключение модели отключено.",
    "vault": "Хранилище ключа недоступно. Проверьте настройку сервера.",
    "stale": "Конфигурация изменилась. Обновите настройки перед повтором.",
    "provider": "Внутренний сервис агента недоступен.",
}

Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_./:@+-]{0,189}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Connection(Strict):
    endpoint: str
    model: Name
    key: SecretStr

    @field_validator("endpoint")
    @classmethod
    def endpoint_valid(cls, v):
        url = safe_url(v)
        if url.endswith("/chat/completions"):
            url = url[: -len("/chat/completions")]
        return url

    def wire(self):
        return dict(
            endpoint=self.endpoint, model=self.model, key=self.key.get_secret_value()
        )


class Completion(Strict):
    connection: Connection
    payload: dict


class Answer(Strict):
    message: dict
    tokens: int | None = Field(default=None, ge=0, strict=True)


def schema(fields):
    return dict(
        type="object",
        properties=fields,
        required=list(fields),
        additionalProperties=False,
    )


def tool(name, description, properties):
    return dict(
        type="function",
        function=dict(
            name=name,
            description=description,
            parameters=schema(properties),
            strict=True,
        ),
    )


def response(name, properties):
    return dict(
        type="json_schema",
        json_schema=dict(name=name, strict=True, schema=schema(properties)),
    )


def infer(request):
    """A single outbound call, without redirects, retries or response logging."""
    conn = request.connection
    key = conn.key.get_secret_value()
    raw = post_json(
        conn.endpoint + "/chat/completions",
        key,
        {**request.payload, "model": conn.model},
    )
    try:
        (choice,) = raw["choices"]
        msg = choice["message"]
        if (
            msg.get("role") != "assistant"
            or msg.get("refusal")
            or choice.get("finish_reason") in {"length", "content_filter"}
        ):
            raise RemoteFailure("format")
        allowed = {
            k: msg[k]
            for k in ("role", "content", "tool_calls")
            if msg.get(k) is not None
        }
        if key and key in json.dumps(allowed, ensure_ascii=False):
            raise RemoteFailure("format")
        usage = (raw.get("usage") or {}).get("total_tokens")
        if type(usage) is not int or usage <= 0 or usage > 10**8:
            usage = None
        return Answer(message=allowed, tokens=usage)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise RemoteFailure("format") from None


def checked_call(msg, valid):
    try:
        (call,) = msg["tool_calls"]
        name = call["function"]["name"]
        key = call["id"]
        if (
            call["type"] != "function"
            or name not in valid
            or not isinstance(key, str)
            or not key
            or len(key) > 180
        ):
            raise RemoteFailure("tool")
        args = parse(call["function"]["arguments"])
        if not isinstance(args, dict):
            raise RemoteFailure("tool")
        return key, name, args
    except (ValueError, TypeError, AttributeError, KeyError):
        raise RemoteFailure("tool") from None


class Echo(Strict):
    result: Literal["ok"]
    marker: str


def probe(send):
    """Two real requests. Only random, non-sensitive test inputs leave the service."""
    code = secrets.token_hex(4)
    messages = [
        dict(
            role="user",
            content=f"Call check_signal with code {code}. Return its marker verbatim with result ok as JSON.",
        )
    ]
    fn = tool(
        "check_signal",
        "Read the synthetic marker for the given code.",
        {"code": {"type": "string"}},
    )
    first = send(
        dict(
            messages=list(messages),
            tools=[fn],
            tool_choice=dict(type="function", function=dict(name="check_signal")),
            parallel_tool_calls=False,
            max_completion_tokens=180,
        )
    )
    ident, _, args = checked_call(first.message, {"check_signal"})
    if args != {"code": code}:
        raise RemoteFailure("tool")
    marker = secrets.token_hex(6)
    messages += [
        first.message,
        dict(role="tool", tool_call_id=ident, content=json.dumps({"marker": marker})),
    ]
    second = send(
        dict(
            messages=messages,
            response_format=response(
                "probe",
                {
                    "result": {"type": "string", "enum": ["ok"]},
                    "marker": {"type": "string"},
                },
            ),
            max_completion_tokens=180,
        )
    )
    try:
        echo = Echo.model_validate(parse(second.message["content"]))
        if echo.marker != marker or second.message.get("tool_calls"):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise RemoteFailure("structure") from None
    return dict(ok=True, tool=True, structured=True)
