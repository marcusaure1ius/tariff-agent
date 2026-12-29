"""Personal studies. Query and result ownership always come from the signed session."""

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import Field

from . import research
from .model_gateway import Strict
from .research_plan import Request

router = APIRouter(prefix="/api/research", tags=["Исследования"])
Key = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Target(Strict):
    id: Key


@router.get("")
def list_studies(
    team: str = Query(default="", max_length=64),
    q: str = Query(default="", max_length=150),
):
    return research.recent(team or None, q)


@router.post("", status_code=202)
def start_study(request: Request, team: str = Query(default="", max_length=64)):
    return research.create(request, team=team or None)


@router.get("/{key}")
def study(key: Key):
    return research.details(key)


@router.post("/cancel")
def cancel(target: Target):
    return research.change(target.id, resume=False)


@router.post("/resume")
def resume(target: Target):
    return research.change(target.id, resume=True)
