"""Administrators only. Invalid secret-bearing input is never echoed back."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from . import identity, model_settings
from .model_gateway import ERRORS
from .public_http import RemoteFailure, parse

router = APIRouter(prefix="/api/access/model", tags=["Модель агента"])


@router.get("")
def profile():
    if not identity.enabled():
        raise identity.AccessError()
    return model_settings.describe()


@router.post("")
async def configure(request: Request):
    if not identity.enabled() or not identity.user().admin:
        raise identity.AccessError()
    try:
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 12_288:
                raise RemoteFailure("size")
            raw.extend(chunk)
        fields = model_settings.Setup.model_validate(parse(bytes(raw)))
        return await run_in_threadpool(model_settings.update, fields)
    except ValidationError:
        raise HTTPException(422, "Проверьте адрес, модель и лимит токенов.") from None
    except RemoteFailure as err:
        raise HTTPException(
            409 if err.code == "stale" else 422,
            ERRORS.get(err.code, ERRORS["provider"]),
        ) from None
