"""Private Agent RPC. Only the API calls this interface over the internal network."""

import os
import secrets

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import agent, assistant, snapshots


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


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=800)


class Fragment(BaseModel):
    quote: str = Field(min_length=1, max_length=2000)


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/internal/v1/ask", dependencies=[Depends(authorize)])
def ask(payload: Question):
    return assistant.ask(payload.text, snapshots.dashboard())


@app.post("/internal/v1/suggest", dependencies=[Depends(authorize)])
def suggest(payload: Fragment):
    return agent.suggest(payload.quote)


def call(method, payload):
    url = os.environ["RADAR_AGENT_URL"].rstrip("/")
    token = os.environ.get("RADAR_AGENT_TOKEN")
    if not token or method not in ("ask", "suggest"):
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
