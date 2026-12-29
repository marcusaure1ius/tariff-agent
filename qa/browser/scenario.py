"""Browser Use Actor scenario. No remote model, cloud sync, or access to real credentials."""

import asyncio
import base64
import os
import re
import tempfile
import time
from pathlib import Path


async def main(profile):
    os.environ.update(
        ANONYMIZED_TELEMETRY="false",
        BROWSER_USE_CLOUD_SYNC="false",
        BROWSER_USE_CONFIG_DIR=profile,
        BROWSER_USE_LOGGING_LEVEL="error",
        BROWSER_USE_DISABLE_AUTO_UPDATE="true",
    )
    from browser_use import Browser

    url = os.environ["RADAR_QA_URL"]
    if not re.fullmatch(r"http://127\.0\.0\.1:\d+", url) or url.endswith(":18731"):
        raise ValueError("Ephemeral local fixture required")
    browser = Browser(
        executable_path=os.environ["CHROMIUM"],
        headless=True,
        user_data_dir=profile + "/browser",
        enable_default_extensions=False,
        allowed_domains=[url],
        keep_alive=False,
    )
    steps = []
    await browser.start()
    page = None
    try:
        page = await browser.new_page(url)

        async def await_control(selector):
            until = time.monotonic() + 12
            while time.monotonic() < until:
                try:
                    matches = await page.get_elements_by_css_selector(selector)
                    if matches:
                        return matches[0]
                except Exception:
                    pass
                await asyncio.sleep(0.15)
            raise RuntimeError("Не найден элемент " + selector)

        await (await await_control("input[name=username]")).fill("radar")
        await (await await_control("input[name=password]")).fill(
            os.environ["RADAR_QA_PASSWORD"]
        )
        await (await await_control("button[type=submit]")).click()
        steps.append("Вход")
        await await_control("button.navTrigger")
        if (
            await page.evaluate(
                "() => document.querySelector('button.navTrigger').offsetWidth > 0"
            )
            == "true"
        ):
            await (await await_control("button.navTrigger")).click()
            await await_control('button.navTrigger[aria-expanded="true"]')
        else:
            await page.set_viewport_size(1440, 920)
        await (await await_control('a[href="#matrix"]')).click()
        steps.append("Матрица")
        await (await await_control("table.matrix tbody button")).click()
        await await_control('dialog[open] a[href^="/api/file/"]')
        text = await page.evaluate(
            "() => document.querySelector('dialog[open]').innerText"
        )
        assert "791" in text and "Эталон QA" in text and "2026-01-01" in text
        href = await page.evaluate(
            """() => document.querySelector('dialog[open] a[href^="/api/file/"]').getAttribute("href")"""
        )
        assert re.fullmatch(r"/api/file/[a-f0-9]{32}#page=1", href)
        steps.append("Ставка, дата и ссылка на документ")
        print("Browser Use · " + " → ".join(steps) + " OK")
    except Exception:
        print("Последний успешный шаг", steps[-1] if steps else "нет")
        if page and "Матрица" in steps:
            Path(".local/reports/browser-failed.png").write_bytes(
                base64.b64decode(await page.screenshot())
            )
        raise
    finally:
        await browser.kill()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as profile:
        asyncio.run(main(profile))
