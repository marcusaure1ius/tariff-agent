"""Personal studies. Query and result ownership always come from the signed session."""

from typing import Annotated

from fastapi import APIRouter
from pydantic import Field

from . import research
from .model_gateway import Strict
from .research_plan import Request

router = APIRouter(prefix="/api/research", tags=["Исследования"])
Key = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Target(Strict):
    id: Key


@router.get("")
def list_studies():
    return research.recent()


@router.post("", status_code=202)
def start_study(request: Request):
    return research.create(request)


@router.get("/{key}")
def study(key: Key):
    return research.details(key)


@router.post("/cancel")
def cancel(target: Target):
    return research.change(target.id, resume=False)


@router.post("/resume")
def resume(target: Target):
    return research.change(target.id, resume=True)
