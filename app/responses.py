"""Small, explicit subset of the Responses API for Radar integration clients."""

import hashlib
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Path
from pydantic import Field, ValidationError, model_validator

from . import (
    api_keys,
    exchange,
    identity,
    model_settings,
    research,
    research_plan,
    research_tools,
    sources,
    structured,
)
from . import identity_db as db
from .model_gateway import Strict

router = APIRouter(prefix="/responses", tags=["Агент"])
MAX_RESULT = 512 * 1024
STATES = {
    "done": "completed",
    "queued": "queued",
    "running": "in_progress",
    "failed": "failed",
    "cancelled": "cancelled",
}
TOOLS = {"tariffs": "rates", "changes": "changes", "news": "news"}


class InputText(Strict):
    type: Literal["input_text"]
    text: str = Field(min_length=1, max_length=2400)


class Prompt(Strict):
    type: Literal["message"] = "message"
    role: Literal["user"]
    content: (
        Annotated[str, Field(min_length=2, max_length=2400)]
        | Annotated[list[InputText], Field(min_length=1, max_length=8)]
    )


class Request(Strict):
    model: Literal["radar-local", "radar-agent"]
    input: (
        Annotated[str, Field(min_length=2, max_length=2400)]
        | Annotated[list[Prompt], Field(min_length=1, max_length=1)]
    )
    metadata: dict[
        Annotated[str, Field(max_length=64)], Annotated[str, Field(max_length=512)]
    ] = Field(
        default_factory=dict,
        max_length=16,
        description="Фильтры bank, service, region, segment, plan, as_of, limit, offset. resource выбирает tariffs, changes или news.",
    )
    background: bool = Field(False, strict=True)
    stream: Literal[False] = False
    store: bool = Field(True, strict=True)
    text: structured.Text = Field(default_factory=structured.Text)

    @model_validator(mode="after")
    def valid(self):
        if not self.background and self.model == "radar-agent":
            raise ValueError("Для выбора инструментов моделью нужно background=true")
        if self.background and not self.store:
            raise ValueError("Фоновому исследованию нужно store=true")
        return self

    @property
    def question(self):
        value = self.input if isinstance(self.input, str) else self.input[0].content
        return value if isinstance(value, str) else " ".join(s.text for s in value)


class Output(Strict):
    type: Literal["output_text"] = "output_text"
    annotations: list = Field(default_factory=list)
    text: str


class Message(Strict):
    id: str
    type: Literal["message"] = "message"
    role: Literal["assistant"] = "assistant"
    status: Literal["completed"] = "completed"
    content: list[Output]


class Error(Strict):
    code: Literal["server_error", "invalid_prompt"]
    message: str


class Response(Strict):
    id: str
    object: Literal["response"] = "response"
    model: str
    created_at: int
    background: bool
    status: Literal["queued", "in_progress", "completed", "failed", "cancelled"]
    output: list[Message]
    tools: list = Field(default_factory=list)
    tool_choice: Literal["none"] = "none"
    parallel_tool_calls: Literal[False] = False
    metadata: dict[str, str]
    error: Error | None = None


def prepare(item):
    meta = item.metadata.copy()
    kind = meta.pop("resource", None)
    if kind and kind not in TOOLS:
        raise identity.AccessError("Выберите tariffs, changes или news", 400)

    def build():
        if kind:
            return [TOOLS[kind]]
        if any(
            k in meta
            for k in ("as_of", "plan", "service", "region", "segment", "category")
        ):
            return ["rates"]
        if "product" in meta or "topic" in meta:
            return ["news"]
        if "start" in meta or "end" in meta:
            return ["changes"]
        order = [
            k
            for k in research_tools.plan(item.question)
            if k in ("rates", "changes", "news")
        ]
        if "rates" not in order:
            order.append("rates")
        return order if item.background else order[:1]

    readers = build()
    if "bank" not in meta:
        mentioned = research_tools.banks_for(item.question, sources.BANKS)
        if len(mentioned) == 1:
            meta["bank"] = mentioned[0]
        elif len(mentioned) > 1:
            raise identity.AccessError(
                "Уточните один банк в metadata.bank или запросите рынок целиком", 400
            )
    if meta.get("bank") and meta["bank"] not in sources.BANKS:
        raise identity.AccessError("Проверьте код банка", 400)
    meta.setdefault("limit", "10")
    try:
        published = exchange.Published(
            **{
                tool: {
                    "rates": exchange.TariffQuery,
                    "news": exchange.FeedQuery,
                    "changes": exchange.EventQuery,
                }[tool].model_validate(meta)
                for tool in readers
            }
        )
        return research_plan.Request(
            question=item.question,
            product="rko",
            banks=[meta["bank"]] if meta.get("bank") else [],
            readers=readers,
            steps=len(readers),
            published=published,
            model=item.model == "radar-agent",
        )
    except ValidationError:
        raise identity.AccessError(
            "Проверьте вопрос и фильтры выбранного ресурса в metadata", 400
        ) from None


def facts(outputs, local, notice="", partial=False):
    data = {
        k: v["published"]
        for v in outputs
        for k, name in TOOLS.items()
        if v["tool"] == name
    }
    if not data:
        raise identity.AccessError("Исследование не вернуло данные", 503)
    primary = next(iter(data))
    first = data[primary]
    summary = " ".join(filter(None, [notice, *[r["summary"] for r in outputs]]))
    lines = [summary]
    for r in outputs:
        for c in r["items"][:4]:
            lines.append(
                f"{c['bank']} · {c['title']} · {c['date']}\n{c['text']}\n{c['url']} {c['location']}".strip()
            )
    return dict(
        **first,
        **data,
        resource=primary,
        summary=summary,
        local=local,
        partial=partial or any(r.get("gaps") for r in outputs),
        notice=notice,
    ), "\n\n".join(lines)


def render(key, created, opts, status, answer=None):
    error = None
    messages = []
    if status == "completed":
        value, display = answer
        fmt = opts["text"]["format"]
        if fmt["type"] == "json_object":
            display = research.encode(value)
        if fmt["type"] == "json_schema":
            try:
                display = research.encode(structured.select(value, fmt["schema"]))
            except ValueError:
                raise identity.AccessError(
                    "Выберите существующие поля и их точные типы в text.format.schema",
                    400,
                ) from None
        if len(display.encode()) > MAX_RESULT:
            raise identity.AccessError("Уменьшите limit или выберите меньше полей", 413)
        messages = [Message(id="msg_" + key[5:], content=[Output(text=display)])]
    if status == "failed":
        error = Error(
            code="server_error",
            message="Исследование остановлено. Сохранённые шаги доступны владельцу.",
        )
    return Response(
        id=key,
        created_at=created,
        model=opts["model"],
        background=opts["background"],
        status=status,
        output=messages,
        error=error,
        metadata=opts["metadata"],
    )


def present(c, row):
    if row["snapshot"]:
        return Response.model_validate_json(row["snapshot"])
    run = c.one(
        "SELECT * FROM research WHERE id=? AND owner=? AND team IS NULL",
        (row["run"], row["owner"]),
    )
    if not run:
        raise identity.AccessError("Ответ недоступен", 404)
    state = json.loads(run["progress"])
    options = json.loads(row["options"])
    answer = None
    status = STATES[run["status"]]
    if status == "completed":
        notice = state["note"] or options.get("notice", "")
        answer = facts(
            research.outputs(c, run["id"]),
            state["local"],
            notice,
            state.get("partial", False),
        )
    try:
        return render(row["id"], row["created"], options, status, answer)
    except identity.AccessError as exc:
        if exc.status not in {400, 413}:
            raise
        result = render(row["id"], row["created"], options, "failed")
        result.error = Error(code="invalid_prompt", message=exc.detail)
        return result


def prior(c, client, unique, signature):
    row = c.one(
        "SELECT * FROM api_responses WHERE client=? AND request_key=? AND expires>?",
        (client.id, unique, identity.now()),
    )
    if not row:
        return
    if row["request_fingerprint"] != signature:
        raise identity.AccessError(
            "Ключ повтора уже использован с другими параметрами", 409
        )
    return present(c, row)


@router.get(
    "/{response_id}",
    summary="Получить состояние или результат исследования",
    operation_id="retrieveResponse",
)
def get(response_id: Annotated[str, Path(pattern=r"^resp_[a-f0-9]{32}$")]) -> Response:
    """Доступен исходному ключу в течение 24 часов. Для повторной проверки используйте тот же ключ."""
    client = api_keys.active()
    with db.connect() as c:
        row = c.one(
            "SELECT * FROM api_responses WHERE client=? AND owner=? AND id=? AND expires>?",
            (client.id, client.principal.id, response_id, identity.now()),
        )
        if row:
            return present(c, row)
    raise identity.AccessError("Ответ недоступен", 404)


@router.post(
    "",
    summary="Задать вопрос или начать фоновое исследование",
    operation_id="createResponse",
    openapi_extra={
        "requestBody": {
            "content": {
                "application/json": {
                    "examples": {
                        "matrix": {
                            "summary": "Подтверждённые условия",
                            "value": {
                                "model": "radar-local",
                                "input": "Какие тарифы у Альфа-Банка?",
                                "metadata": {
                                    "resource": "tariffs",
                                    "bank": "alfa",
                                    "as_of": "2027-01-15",
                                },
                                "text": {"format": {"type": "json_object"}},
                            },
                        },
                        "research": {
                            "summary": "Фоновая проверка по рынку",
                            "value": {
                                "model": "radar-local",
                                "input": "Как изменились тарифы? Проверь новости.",
                                "background": True,
                            },
                        },
                    }
                }
            }
        }
    },
)
def create(
    item: Request,
    idempotency_key: Annotated[
        str | None, Header(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")
    ] = None,
) -> Response:
    """Поддерживаются строка или одно сообщение пользователя, json_object, строгий json_schema и фоновые исследования. Модель radar-local читает опубликованные данные. radar-agent в фоне выбирает порядок чтения через настроенную модель. При сбое работа продолжается локально."""
    client = api_keys.active()
    if idempotency_key and not item.store:
        raise identity.AccessError("Ключ повтора требует store=true", 400)
    signature = hashlib.sha256(
        json.dumps(item.model_dump(mode="json", by_alias=True), sort_keys=True).encode()
    ).hexdigest()
    if idempotency_key:
        with db.connect() as c:
            if existing := prior(c, client, idempotency_key, signature):
                return existing
    req = prepare(item)
    options = item.model_dump(mode="json", by_alias=True, exclude={"input"})
    key = "resp_" + identity.uid()
    created = identity.now()
    result = None
    if not item.background:
        tool = req.readers[0]
        output = exchange.publish(req.published, tool)
        result = render(
            key, created, options, "completed", facts([dict(output, tool=tool)], True)
        )
        if not item.store:
            return result
    with db.connect(write=True) as c:
        if not c.one(
            "SELECT id FROM api_clients WHERE id=? AND revoked IS NULL AND expires>?",
            (client.id, identity.now()),
        ):
            raise identity.AccessError("Ключ отозван", 401)
        c.run("DELETE FROM api_responses WHERE expires<=?", (identity.now(),))
        if idempotency_key and (
            existing := prior(c, client, idempotency_key, signature)
        ):
            return existing
        if (
            c.one(
                "SELECT count(*) AS n FROM api_responses WHERE owner=?",
                (client.principal.id,),
            )["n"]
            >= 500
        ):
            raise identity.AccessError(
                "Достигнут лимит сохранённых ответов. Для разового запроса выберите store=false",
                429,
            )
        run = None
        if item.background:
            if req.model:
                profile = model_settings.current(c)
                if not (profile and profile["enabled"] and profile["verified"]):
                    req = req.model_copy(update={"model": False})
                    options["notice"] = (
                        "Внешняя модель выключена. Использованы локальные инструменты."
                    )
            report = research.enqueue(
                c, req, client.principal.id, origin="response:" + key
            )
            run = report["id"]
        c.run(
            """INSERT INTO api_responses(id,client,owner,run,request_key,request_fingerprint,created,expires,options,snapshot)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                key,
                client.id,
                client.principal.id,
                run,
                idempotency_key,
                signature,
                created,
                created + identity.DAY,
                research.encode(options),
                result.model_dump_json() if result else None,
            ),
        )
        return result or render(key, created, options, "queued")
