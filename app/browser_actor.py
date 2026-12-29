"""Browser Use Actor running without a public network, database or model credentials.

Use the locked browser environment. All network requests from a fresh target are
answered by the caller's short-lived read grant. The browser accepts no prompts.
"""

import asyncio
import base64
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path


def binary():
    override = os.getenv("CHROMIUM")
    if override:
        return override
    folder = Path(os.getenv("PLAYWRIGHT_BROWSERS_PATH", "/ms-playwright"))
    for pattern in (
        "chromium_headless_shell-*/**/chrome-headless-shell",
        "chromium_headless_shell-*/**/headless_shell",
    ):
        for candidate in folder.glob(pattern):
            if candidate.is_file():
                return str(candidate)
    return shutil.which("google-chrome") or shutil.which("chromium")


async def view(job, fetch, folder):
    os.environ.update(
        ANONYMIZED_TELEMETRY="false",
        BROWSER_USE_CLOUD_SYNC="false",
        BROWSER_USE_CONFIG_DIR=folder,
        BROWSER_USE_LOGGING_LEVEL="error",
        BROWSER_USE_DISABLE_AUTO_UPDATE="true",
    )
    from browser_use import Browser

    if not binary():
        raise RuntimeError("Chromium is not installed")
    browser = Browser(
        executable_path=binary(),
        headless=True,
        keep_alive=False,
        user_data_dir=folder + "/profile",
        enable_default_extensions=False,
        args=[
            "--proxy-server=http://127.0.0.1:9",
            "--proxy-bypass-list=<-loopback>",
            "--disable-background-networking",
            "--disable-extensions",
            "--disable-sync",
            "--disable-quic",
            "--disable-component-update",
            "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        ],
        allowed_domains=job["domains"],
    )
    tasks = set()
    try:
        await asyncio.wait_for(browser.start(), 25)
        page = await browser.new_page()
        session = await page._ensure_session()
        client = browser.cdp_client
        seen = 0

        async def respond(event):
            nonlocal seen
            request = event["request"]
            kind = event["resourceType"]
            seen += 1
            key = event["requestId"]
            try:
                if (
                    seen > 100
                    or request["method"] != "GET"
                    or kind not in {"Document", "Script", "Stylesheet", "XHR", "Fetch"}
                ):
                    raise ValueError("excluded")
                resource = await fetch(request["url"], kind)
                if not resource:
                    raise ValueError("unavailable")
                headers = [
                    {"name": "Content-Type", "value": resource["type"]},
                    {"name": "Cache-Control", "value": "no-store"},
                    {"name": "Referrer-Policy", "value": "no-referrer"},
                    {
                        "name": "Content-Security-Policy",
                        "value": "object-src 'none'; frame-src 'none'; worker-src 'none'; form-action 'none'; base-uri 'self'; connect-src https:",
                    },
                ]
                if resource.get("location"):
                    headers.append({"name": "Location", "value": resource["location"]})
                await client.send.Fetch.fulfillRequest(
                    {
                        "requestId": key,
                        "responseCode": resource["status"],
                        "responseHeaders": headers,
                        "body": resource["data"],
                    },
                    session_id=session,
                )
            except Exception:
                try:
                    await client.send.Fetch.failRequest(
                        {"requestId": key, "errorReason": "BlockedByClient"},
                        session_id=session,
                    )
                except Exception:
                    pass

        def paused(event, sid):
            if sid == session:
                task = asyncio.create_task(respond(event))
                tasks.add(task)
                task.add_done_callback(tasks.discard)

        client.register.Fetch.requestPaused(paused)
        await client.send.Fetch.enable(
            {"patterns": [{"urlPattern": "*"}]}, session_id=session
        )
        result = []
        for url in job["pages"][:3]:
            try:
                await asyncio.wait_for(page.goto(url), 12)
                # Render public navigation including JS-created anchors. No arbitrary
                # script, selector or click instruction comes from the question.
                links = []
                for _ in range(9):
                    await asyncio.sleep(0.3)
                    raw = await page.evaluate("""() => JSON.stringify({
                      current: location.href,ready:document.readyState,
                      links: Array.from(document.querySelectorAll('a[href]')).slice(0,500).map(a =>
                        [a.href.slice(0,1800),(a.textContent || a.title || '').trim().slice(0,240)])
                    })""")
                    data = json.loads(raw)
                    links = data["links"]
                    if data["ready"] == "complete" and links and not tasks and _ >= 2:
                        break
                result.append(dict(url=data["current"], entry=url, links=links))
            except Exception:
                continue
        return dict(pages=result, attempted=seen)
    finally:
        for task in tuple(tasks):
            task.cancel()
        await browser.stop()


async def run(job):
    import httpx

    async with httpx.AsyncClient(
        trust_env=False, timeout=10, follow_redirects=False
    ) as client:

        async def fetch(url, kind):
            r = await client.post(
                os.environ["RADAR_ASSET_URL"],
                json=dict(url=url, kind=kind),
                headers={"Authorization": "Bearer " + job["grant"]},
            )
            r.raise_for_status()
            return r.json()

        with tempfile.TemporaryDirectory() as folder:
            return await asyncio.wait_for(view(job, fetch, folder), 70)


if __name__ == "__main__":
    # The parent reads a dedicated file descriptor. SDK diagnostics are discarded.
    job = json.load(sys.stdin)
    value = asyncio.run(run(job))
    os.write(
        1,
        (
            "RADAR_RESULT="
            + base64.b64encode(json.dumps(value, ensure_ascii=False).encode()).decode()
            + "\n"
        ).encode(),
    )
