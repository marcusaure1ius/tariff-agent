"""Spend reservations use a separate transaction, never held over a network call."""

import json
import math
import os
import ssl
import threading
import time
from contextvars import ContextVar, copy_context
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import truststore

from . import config, db

batch = threading.local()
run_id = ContextVar("run_id", default="")


def tracked(fn):
    """Propagate attribution when a single job uses multiple worker threads."""
    ctx = copy_context()

    def invoke(*args, **kwargs):
        return ctx.copy().run(fn, *args, **kwargs)

    return invoke


def cost_for(jid):
    prefix = "run:" + jid + ":"
    with db.ledger() as run:
        row = run(
            "select coalesce(sum(actual),0),coalesce(sum(case when actual is null then reserved else 0 end),0) from spend where substr(id,1,?)=?",
            (len(prefix), prefix),
        ).fetchone()
    return dict(cost=round(float(row[0]), 6), reserved=round(float(row[1]), 6))


TZ = ZoneInfo("Europe/Moscow")


def day():
    return datetime.now(TZ).date().isoformat()


def limit():
    base = min(500, max(0, float(os.getenv("POLZA_DAILY_LIMIT", "500"))))
    return base + (500 if os.getenv("POLZA_BONUS_DAY") == day() else 0)


def model():
    return os.getenv("RADAR_MODEL", config.FLASH)


def context():
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


class BudgetError(Exception):
    pass


def reserve(name, rub, purpose):
    if not math.isfinite(rub) or rub <= 0:
        raise ValueError("Invalid reservation")
    request_id = ("run:" + run_id.get() + ":" if run_id.get() else "") + uuid4().hex
    with db.ledger() as run:
        today = day()
        if getattr(batch, "day", today) != today:
            raise BudgetError("Завершились бюджетные сутки")
        spent = run(
            "select coalesce(sum(coalesce(actual,reserved)),0) from spend where day=?",
            (today,),
        ).fetchone()[0]
        if float(spent) + rub > limit():
            raise BudgetError("Лимит Polza.ai на сегодня исчерпан")
        if purpose == "service_review":
            review = run(
                "select coalesce(sum(coalesce(actual,reserved)),0) from spend where day=? and purpose=?",
                (today, purpose),
            ).fetchone()[0]
            if float(review) + rub > 150:
                raise BudgetError("Лимит на сопоставление услуг исчерпан")
        if name == config.PRO:
            pro = run(
                "select coalesce(sum(coalesce(actual,reserved)),0) from spend where day=? and model=?",
                (today, name),
            ).fetchone()[0]
            if float(pro) + rub > float(os.getenv("PRO_LIMIT", "40")):
                raise BudgetError("Исчерпан резерв сложных запросов")
        run(
            "insert into spend(id,day,model,reserved,status,purpose) values(?,?,?,?,'pending',?)",
            (request_id, today, name, rub, purpose),
        )
    return request_id


def settle(request_id, cost, status):
    with db.ledger() as run:
        run("update spend set actual=?,status=? where id=?", (cost, status, request_id))


def report():
    with db.ledger() as run:
        rows = run(
            "select model,count(*),sum(coalesce(actual,0)),sum(case when actual is null then reserved else 0 end) from spend where day=? group by model",
            (day(),),
        ).fetchall()
        recent = run(
            "select actual from spend where day=? and model=? and purpose='extract' and status='ok' and actual is not null order by at desc limit 50",
            (day(), model()),
        ).fetchall()
    result = [
        dict(model=m, calls=n, cost=round(float(c), 6), reserved=round(float(r), 6))
        for m, n, c, r in rows
    ]
    return dict(
        limit=limit(),
        day=day(),
        models=result,
        averageTextCost=round(sum(float(r[0]) for r in recent) / len(recent), 6)
        if recent
        else None,
        spent=round(sum(x["cost"] for x in result), 6),
        reserved=round(sum(x["reserved"] for x in result), 6),
        enabled=bool(config.key()),
        model=model(),
    )


def bootstrap():
    from . import store

    file = store.ROOT / "pilot.json"
    if file.exists():
        with db.ledger() as run:
            for i, x in enumerate(json.loads(file.read_text())):
                run(
                    "insert into spend(id,day,model,reserved,actual,status,purpose) values(?,?,?,?,?,'ok','pilot') on conflict(id) do nothing",
                    (
                        "pilot" + str(i),
                        datetime.fromtimestamp(file.stat().st_mtime, TZ)
                        .date()
                        .isoformat(),
                        x["model"],
                        x["cost"],
                        x.get("usage", {}).get("cost_rub"),
                    ),
                )


_prices = {}
_mutex = threading.Lock()


def rates(name):
    with _mutex:
        if _prices.get("expiry", 0) < time.time():
            r = httpx.get(
                config.BASE + "/models",
                headers={"Authorization": "Bearer " + config.key()},
                timeout=20,
                verify=context(),
            )
            for m in r.raise_for_status().json()["data"]:
                price = (m.get("top_provider") or {}).get("pricing") or {}
                if price.get("currency") == "RUB" and price.get("prompt_per_million"):
                    _prices[m["id"]] = (
                        float(price["prompt_per_million"]),
                        float(price.get("completion_per_million") or 0),
                    )
            _prices["expiry"] = time.time() + 900
        if name not in _prices:
            raise BudgetError("Не удалось проверить цену модели")
        return _prices[name]


def call(path, payload, purpose, stream=False):
    if not config.key():
        raise BudgetError("Ключ не настроен")
    name = payload["model"]
    pin, pout = rates(name)
    input_cap = len(json.dumps(payload, ensure_ascii=False).encode()) + 2000
    if "image_url" in str(payload):
        input_cap = max(
            80000,
            len(
                json.dumps(payload.get("messages", [])[:1], ensure_ascii=False).encode()
            )
            + 20000,
        )
    output_cap = payload.get("max_tokens") or payload.get("max_completion_tokens") or 0
    if path != "/embeddings" and name != config.JEV and not output_cap:
        raise BudgetError("Не задан предел ответа")
    # Reserve with a margin for routing and tokenizer differences. Unknown cost stays reserved.
    amount = round(max(0.03, (input_cap * pin + output_cap * pout) * 10 / 1e6), 6)
    rid = reserve(name, amount, purpose)
    try:
        r = httpx.post(
            config.BASE + path,
            headers={"Authorization": "Bearer " + config.key()},
            json=payload,
            timeout=85,
            verify=context(),
        )
        r.raise_for_status()
        if stream:
            frames = [
                json.loads(line[5:])
                for line in r.text.splitlines()
                if line.startswith("data:") and line[5:].strip() not in ("[DONE]", "")
            ]
            usage = next(
                (x.get("usage") for x in reversed(frames) if x.get("usage")), {}
            )
        else:
            usage = r.json().get("usage") or {}
        cost = usage.get("cost_rub", usage.get("cost"))
        settle(rid, float(cost) if cost is not None else None, "ok")
        return r
    except Exception as e:
        settle(rid, None, "uncertain")
        raise RuntimeError(
            "Polza.ai · "
            + (
                str(e.response.status_code)
                if isinstance(e, httpx.HTTPStatusError)
                else type(e).__name__
            )
        ) from None


def structured(messages, schema, purpose="extract", name=None, tokens=3500):
    payload = dict(
        model=name or model(),
        messages=messages,
        max_tokens=tokens,
        reasoning={"enabled": False},
        temperature=0.1,
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "Answer", "schema": schema.model_json_schema()},
        },
    )
    if payload["model"] == config.FLASH:
        # The provider ignores enabled=false for this model. Use the nested effort.
        payload["reasoning"] = {"effort": "none"}
        payload["response_format"] = {"type": "json_object"}
    data = call("/chat/completions", payload, purpose).json()
    choice = data["choices"][0]
    content = choice["message"].get("content")
    usage = data.get("usage") or {}
    reasoning = (usage.get("completion_tokens_details") or {}).get(
        "reasoning_tokens"
    ) or 0
    if not content and reasoning and reasoning >= tokens:
        raise BudgetError(
            "Модель исчерпала ответ на рассуждениях. Разбор приостановлен."
        )
    if not content or choice["finish_reason"] == "length":
        raise ValueError(
            "Incomplete output "
            + str(choice["finish_reason"])
            + " size "
            + str(len(content or ""))
        )
    return schema.model_validate_json(content)


class MeteredTransport(httpx.AsyncBaseTransport):
    """Meter each provider request, including extra turns initiated by Strands."""

    def __init__(self):
        self.turns = 0

    async def handle_async_request(self, request):
        import asyncio

        self.turns += 1
        if self.turns > 5:
            raise BudgetError("Лимит шагов агента")
        payload = json.loads(await request.aread())
        payload.pop("max_completion_tokens", None)
        payload.update(max_tokens=1800, reasoning_effort="none")
        response = await asyncio.to_thread(
            call, "/chat/completions", payload, "strands", bool(payload.get("stream"))
        )
        return httpx.Response(
            200,
            headers={"content-type": response.headers["content-type"]},
            content=response.content,
        )


def strands_model():
    import openai
    from strands.models.openai import OpenAIModel

    client = openai.AsyncOpenAI(
        base_url=config.BASE,
        api_key=config.key(),
        max_retries=0,
        http_client=httpx.AsyncClient(transport=MeteredTransport()),
    )
    return OpenAIModel(model_id=model(), client=client)
