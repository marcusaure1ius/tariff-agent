"""Internal Browser Use worker. No database, data mount, model keys or Internet route."""

import base64
import json
import os
import signal
import subprocess
import threading

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field


class Visit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grant: str = Field(pattern=r"^[\w-]{30,80}$")
    domains: list[str] = Field(min_length=1, max_length=40)
    pages: list[str] = Field(min_length=1, max_length=3)


app = FastAPI(
    title="Private Browser Use", docs_url=None, redoc_url=None, openapi_url=None
)
slot = threading.Lock()


@app.get("/health")
def health():
    from .browser_actor import binary

    return {"ok": bool(binary() and os.path.isfile(runtime()))}


def runtime():
    return os.environ.get(
        "RADAR_BROWSER_PYTHON", "/radar/agent-browser/.venv/bin/python"
    )


def invoke(request):
    env = {
        k: os.environ[k]
        for k in (
            "HOME",
            "PATH",
            "PLAYWRIGHT_BROWSERS_PATH",
            "RADAR_ASSET_URL",
            "CHROMIUM",
            "LANG",
        )
        if k in os.environ
    }
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
    with subprocess.Popen(
        [runtime(), "-m", "app.browser_actor"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    ) as proc:
        try:
            data, _ = proc.communicate(request.model_dump_json().encode(), timeout=80)
            if proc.returncode:
                raise ValueError("actor")
            encoded = next(
                s[13:] for s in data.splitlines() if s.startswith(b"RADAR_RESULT=")
            )
            if len(encoded) > 6 * 1024 * 1024:
                raise ValueError("size")
            return json.loads(base64.b64decode(encoded, validate=True))
        finally:
            # The subprocess owns this process group, including a possible orphan renderer.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


@app.post("/visit")
def visit(request: Visit):
    if any(len(p) > 2048 or not p.startswith("https://") for p in request.pages):
        raise HTTPException(422, "Недопустимая страница")
    if not slot.acquire(blocking=False):
        raise HTTPException(429, "Браузер занят")
    try:
        return invoke(request)
    except (OSError, ValueError, StopIteration, subprocess.SubprocessError):
        raise HTTPException(503, "Браузер не завершил проверку") from None
    finally:
        slot.release()
