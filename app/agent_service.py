"""Private Agent RPC. Only the API calls this interface over the internal network."""

import os
import secrets

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import (
    agent,
    assistant,
    book_rules,
    browser_grants,
    mcp_reader,
    model_gateway,
    research_tools,
    snapshots,
)
from .public_http import RemoteFailure


def authorize(authorization: str = Header(default="")):
    token = os.getenv("RADAR_AGENT_TOKEN", "")
    if not token or not secrets.compare_digest(
        authorization.encode(), ("Bearer " + token).encode()
    ):
        raise HTTPException(401, "Нет доступа")


app = FastAPI(
    title="Radar internal agent", docs_url=None, redoc_url=None, openapi_url=None
)


app.add_middleware(snapshots.Capacity)
app.post("/internal/v1/browse/asset")(browser_grants.get_asset)


@app.exception_handler(RequestValidationError)
async def reject_invalid_input(_, exc):
    # This service accepts secret-bearing messages. Never return their fields.
    return JSONResponse(
        {"detail": "Не удалось прочитать запрос к сервису агента"}, status_code=422
    )


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=800)


class Routed(Question):
    intent: agent.Intent


class Fragment(BaseModel):
    quote: str = Field(min_length=1, max_length=2000)


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/internal/v1/ask", dependencies=[Depends(authorize)])
def ask(payload: Question):
    if research_tools.wants_transfer(payload.text):
        return research_tools.transfer_answer(payload.text)
    if research_tools.wants_packages(payload.text):
        return research_tools.package_answer(payload.text)
    if bank := research_tools.edition_bank(payload.text):
        return research_tools.edition_answer(payload.text, bank)
    if research_tools.wants_sites(payload.text):
        return research_tools.site_answer(payload.text)
    if bank := research_tools.deposit_bank(payload.text):
        return research_tools.deposit_answer(payload.text, bank)
    if target := research_tools.balance_target(payload.text):
        return research_tools.balance_answer(payload.text, *target)
    return assistant.ask(payload.text, snapshots.dashboard())


@app.post("/internal/v1/lookup", dependencies=[Depends(authorize)])
def lookup(payload: Routed):
    if research_tools.wants_transfer(payload.text):
        return research_tools.transfer_answer(payload.text)
    if research_tools.wants_packages(payload.text):
        return research_tools.package_answer(payload.text)
    if bank := research_tools.edition_bank(payload.text):
        return research_tools.edition_answer(payload.text, bank)
    if research_tools.wants_sites(payload.text):
        return research_tools.site_answer(payload.text)
    if bank := research_tools.deposit_bank(payload.text):
        return research_tools.deposit_answer(payload.text, bank)
    if target := research_tools.balance_target(payload.text):
        return research_tools.balance_answer(payload.text, *target)
    return assistant.fallback(
        payload.text, snapshots.dashboard(), intent=payload.intent
    )


@app.post("/internal/v1/suggest", dependencies=[Depends(authorize)])
def suggest(payload: Fragment):
    return agent.suggest(payload.quote)


def call(method, payload):
    url = os.environ["RADAR_AGENT_URL"].rstrip("/")
    token = os.environ.get("RADAR_AGENT_TOKEN")
    if not token or method not in ("ask", "suggest", "lookup", "research", "skill"):
        raise HTTPException(503, "Агент не настроен")
    try:
        with httpx.Client(
            trust_env=False, timeout=httpx.Timeout(120, connect=5)
        ) as client:
            response = client.post(
                url + "/internal/v1/" + method,
                json=payload.model_dump(mode="json"),
                headers={"Authorization": "Bearer " + token},
            )
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(
            503, "Агент временно недоступен. Тарифы и история остаются доступны."
        ) from None


@app.post("/internal/v1/research", dependencies=[Depends(authorize)])
def read_for_research(payload: research_tools.Read):
    return research_tools.execute(payload)


@app.post("/internal/v1/skill", dependencies=[Depends(authorize)])
def apply_skill(payload: book_rules.Check):
    return book_rules.execute(payload)


@app.post("/internal/v1/connector", dependencies=[Depends(authorize)])
def read_connector(payload: mcp_reader.Link):
    try:
        return {"items": mcp_reader.fetch(payload)}
    except RemoteFailure as exc:
        return {"error": exc.code}


@app.post("/internal/v1/model", dependencies=[Depends(authorize)])
def infer(payload: model_gateway.Completion):
    try:
        return model_gateway.infer(payload)
    except RemoteFailure as exc:
        return {"error": exc.code}


def complete(request):
    root = os.getenv("RADAR_AGENT_URL", "").rstrip("/")
    if not root:
        return model_gateway.infer(request)
    token = os.getenv("RADAR_AGENT_TOKEN")
    if not token:
        raise RemoteFailure("provider")
    try:
        with httpx.Client(
            trust_env=False, timeout=httpx.Timeout(45, connect=4)
        ) as client:
            r = client.post(
                root + "/internal/v1/model",
                json=dict(
                    connection=request.connection.wire(), payload=request.payload
                ),
                headers={"Authorization": "Bearer " + token},
            )
            r.raise_for_status()
            body = r.json()
            if isinstance(body, dict) and body.get("error") in model_gateway.ERRORS:
                raise RemoteFailure(body["error"])
            return model_gateway.Answer.model_validate(body)
    except RemoteFailure:
        raise
    except (httpx.HTTPError, ValueError, TypeError):
        raise RemoteFailure("provider") from None
