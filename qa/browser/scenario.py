"""Browser Use Actor scenario. No remote model, cloud sync, or access to real credentials."""

import asyncio
import base64
import os
import re
import shutil
import tempfile
import time
from pathlib import Path


async def start_browser(create):
    """Retry a timeout only before the first navigation to the local fixture."""
    for attempt in (1, 2):
        session = create(attempt)
        try:
            await asyncio.wait_for(session.start(), timeout=30)
        except TimeoutError:
            await asyncio.wait_for(session.kill(), timeout=10)
            if attempt == 2:
                raise
            print(
                "Browser Use · Chrome не запустился за 30 с. Второй запуск с чистым профилем.",
                flush=True,
            )
        except BaseException:
            await asyncio.wait_for(session.kill(), timeout=10)
            raise
        else:
            return session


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
    # The Ubuntu runner's system Chrome has its own sandbox integration.
    # Keep the sandbox enabled and use a fresh profile for this fixture only.
    chrome = os.environ["CHROMIUM"]
    if os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("RUNNER_OS") == "Linux":
        chrome = shutil.which("google-chrome") or shutil.which("google-chrome-stable")
        if not chrome:
            raise RuntimeError("Google Chrome отсутствует в образе Ubuntu")
        print("Browser Use · системный Chrome для локальной фикстуры", flush=True)

    def create(attempt):
        return Browser(
            executable_path=chrome,
            headless=True,
            user_data_dir=str(Path(profile) / f"browser-{attempt}"),
            enable_default_extensions=False,
            allowed_domains=[url],
            keep_alive=False,
        )

    browser = await start_browser(create)
    steps = []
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
            tab = await page.evaluate(
                """() => document.querySelector('.plTabs [aria-pressed="true"]')?.dataset.product || '-'"""
            )
            raise RuntimeError(f"Не найден элемент {selector}, активная вкладка {tab}")

        async def click_control(selector):
            # A result scroll is scheduled in requestAnimationFrame. Wait for the
            # viewport to settle before the Actor obtains its click coordinates.
            await await_control(selector)
            ready = await page.evaluate(
                """(selector) => new Promise(resolve => {
                  let previous = "", frames = 0;
                  const check = () => {
                    const el = document.querySelector(selector);
                    if (!el || ++frames > 90) return resolve(false);
                    const rect = el.getBoundingClientRect();
                    const x = rect.x + rect.width/2, y = rect.y + rect.height/2;
                    const hit = el.contains(document.elementFromPoint(x, y));
                    if (!hit || frames === 1) {
                      el.scrollIntoView({block:"center", inline:"nearest", behavior:"instant"});
                      previous = "";
                    } else {
                      const position = [x, y, rect.width, rect.height].join(",");
                      if (previous === position && !el.disabled) return resolve(true);
                      previous = position;
                    }
                    requestAnimationFrame(check);
                  };
                  requestAnimationFrame(check);
                })""",
                selector,
            )
            if ready.lower() != "true":
                raise RuntimeError("Элемент перекрыт или смещается " + selector)
            await (await await_control(selector)).click()

        await (await await_control("input[name=username]")).fill("radar")
        await (await await_control("input[name=password]")).fill(
            os.environ["RADAR_QA_PASSWORD"]
        )
        await (await await_control("button[type=submit]")).click()
        steps.append("Вход")
        await await_control("button.navTrigger")
        if (
            await page.evaluate(
                "() => String(document.querySelector('button.navTrigger').offsetWidth > 0)"
            )
            == "true"
        ):
            await (await await_control("button.navTrigger")).click()
            await await_control('button.navTrigger[aria-expanded="true"]')
        else:
            await page.set_viewport_size(1440, 920)
        await (await await_control('a[href="#matrix"]')).click()
        steps.append("Матрица")
        # The async scenario above the matrix can move the row during a click.
        await await_control(".scenario .assumptions")
        await click_control("table.matrix tbody button")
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
        print("RADAR_PROOF browser_use rko 791")
        await (await await_control('dialog[open] [aria-label="Закрыть"]')).click()
        await page.set_viewport_size(1440, 920)
        await page.goto(url + "/#savings")
        await await_control("table.savTable tbody button")
        steps.append("Карта условий")

        async def fill_field(label, value):
            control = await await_control('input[aria-label="' + label + '"]')
            await control.scroll_into_view()
            await control.fill(str(value))

        for product, expected in (
            ("savings", "700,00"),
            ("deposit", "700,00"),
            ("overnight", "70,00"),
            ("tax", "6000,00"),
        ):
            await click_control('.plTabs button[data-product="' + product + '"]')
            await await_control(
                '.plTabs button[aria-pressed="true"][data-product="' + product + '"]'
            )
            await await_control(".plResult")
            # Native date fields depend on the browser locale. Dispatch a controlled ISO date.
            await page.evaluate("""() => {
              const e=document.querySelector('.plForm input[type="date"]');
              Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,'2026-12-29');
              e.dispatchEvent(new Event('input',{bubbles:true}));
            }""")
            if product != "tax":
                await fill_field("Сумма размещения", "365000")
            if product != "overnight":
                await fill_field("Срок", "10")
            await click_control(".plTrial input[type=checkbox]")
            if product != "tax":
                await fill_field("Своя ставка годовых", "7")
            await click_control(".plForm button[type=submit]")
            await await_control(".plOwn .plStats")
            field = "В резерв" if product == "tax" else "Доход"
            detail = await page.evaluate(
                """() => Array.from(document.querySelectorAll('.plOwn .plStats > div'))
                    .filter(x=>x.querySelector('span').innerText===%s)
                    .map(x=>x.querySelector('strong').innerText).join('|')"""
                % repr(field)
            )
            assert expected + "₽" == re.sub(r"\s+", "", detail), (product, detail)
            steps.append(product)
            print("RADAR_PROOF browser_use", product, expected)
        print("Browser Use · " + " → ".join(steps) + " OK")
    except Exception:
        print("Последний успешный шаг", steps[-1] if steps else "нет")
        if page and "Матрица" in steps:
            Path(".local/reports/browser-failed.png").write_bytes(
                base64.b64decode(await page.screenshot())
            )
        raise
    finally:
        await asyncio.wait_for(browser.kill(), timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as profile:
        asyncio.run(main(profile))
