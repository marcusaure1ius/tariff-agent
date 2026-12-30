"""Launch two independent browser clients against an ephemeral local API."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import bcrypt
import uvicorn

from app import (
    collect,
    config,
    market,
    official_pages,
    roster,
    rss_updates,
    scenarios,
    store,
    supplement,
)


def seed_site_edit():
    """A public page is a prompt to compare editions, not a verified rate."""
    from app.source_map import PLACEMENTS

    url = PLACEMENTS["sber"]["deposit"]
    for day, number in [(3, "10,05"), (4, "10,75"), (5, "10,75")]:
        sample = official_pages.sample(
            f"<h1>Депозиты для бизнеса</h1><p>До {number}% годовых Для новых клиентов по депозиту с плавающей ставкой</p>",
            {"kind": "page", "url": url},
            url,
        )
        market.save_check(
            "sber",
            dict(
                date=f"2026-12-0{day}T12:30:00+03:00",
                captureId=store.uid(),
                logs=[],
                count=0,
                attempts=[dict(kind="page", url=url, state="ok")],
                officialPages=[sample],
            ),
        )


def seed_product_gap():
    from app.source_map import PLACEMENTS

    url = PLACEMENTS["fora"]["deposit"]
    first = "2026-12-14T18:06:37+03:00"
    later = "2026-12-18T06:04:00+03:00"
    example = official_pages.sample(
        "<main><h1>Контрольная страница</h1><p>Ставка по депозиту определяется индивидуально.</p></main>",
        {"url": url, "kind": "page"},
        url,
    )
    for at, failed in [(first, False), (later, True)]:
        market.save_check(
            "fora",
            dict(
                count=0,
                logs=[],
                files=[],
                failed=[url] if failed else [],
                date=at,
                captureId=store.uid(),
                officialPages=[] if failed else [example],
                attempts=[
                    dict(
                        url=url,
                        kind="page",
                        state="error" if failed else "ok",
                        at=at,
                        reason="На странице нет доступного текста" if failed else "",
                    )
                ],
            ),
        )


def seed():
    store.initialize()
    content = "Ведение счёта 791 руб."
    store.ingest(
        "alfa",
        "https://example.org/qa/rko.xlsx",
        content.encode(),
        "Контрольный пример",
        "Эталон QA",
        text={"Стр. 1": content},
        profile=dict(segment="ЮЛ", region="Москва", start="2026-01-01"),
    )
    doc = store.load()["docs"][0]
    store.approve(doc["id"], doc["rows"][0]["id"], {})
    table = "Ведение счёта 777 руб."
    store.ingest(
        "alfa",
        "https://example.org/qa/page#table-1",
        table.encode(),
        "Тарифная страница",
        "Эталон QA",
        text={"Таблица 1": table},
        profile=dict(segment="ЮЛ", region="Москва", start="2026-01-01"),
    )
    page = store.load()["docs"][0]
    store.approve(page["id"], page["rows"][0]["id"], {})
    for area, day, price in [
        ("Россия", "2027-01-01", 30),
        ("Казань", "2027-01-15", 25),
    ]:
        terms = f"Пакет «Тариф по региону»\nРегион: {area}\nСегмент: ИП\nДействует с {day}\nПлатёж в другой банк {price} руб."
        store.ingest(
            "bspb",
            "https://example.org/qa/" + day + ".pdf",
            terms.encode(),
            "Зона",
            text={"Стр. 1": terms},
        )
        document = store.load()["docs"][0]
        store.approve(document["id"], document["rows"][0]["id"], {})
    for slot, name, day, amount in [
        (0, "Деловой", "01", "2"),
        (1, "Деловой", "15", "0,2"),
        (2, "Спорный", "10", "3"),
        (3, "Спорный", "10", "4"),
        (4, "По договору", "10", "5*"),
    ]:
        fee = amount.removesuffix("*") + " %" + ("*" if amount.endswith("*") else "")
        body = f"Тарифный пакет «{name}»\nДействует с {day}.02.2026\nРегион: Россия\nСегмент: ИП\nПереводы физическим лицам {fee}"
        link = "https://www.tbank.ru/business/tariffs/"
        sample = official_pages.sample(
            f"<h1>Условия для предпринимателя</h1><p>Срок акции в днях · {slot + 1}</p>",
            {"kind": "terms", "url": link},
            link,
        )
        market.save_check(
            "tbank",
            dict(
                officialPages=[sample],
                captureId="qa-" + str(slot),
                date="2026-02-01T10:00:00+03:00",
                count=0,
                logs=[],
                tables=[["https://www.tbank.ru/business/tariffs/", slot, body]],
            ),
        )
    # Isolated test edition for the reference-only price. Never publish it as a dated observation.
    ref = {
        "Стр. 1": "Действует с 08.12.2026",
        "Стр. 4": "Простой Продвинутый Профессиональный\nИП и юр. лицам в другие банки по номеру счета\nили через Систему Быстрых Платежей (СБП) 49 ₽ 29 ₽ 19 ₽",
    }
    store.ingest(
        "tbank",
        "https://example.org/qa/checked.pdf",
        "\n".join(ref.values()).encode(),
        "Образец",
        text=ref,
        capture=dict(observed=store.now(), id="qa-rates", revision="qa"),
    )
    scenarios.EDITIONS["tbank"] = store.load()["docs"][0]["hash"]
    # A stale calculation must be traceable to the last failed file even
    # after a later check skips the document. No real bank data is required.
    paused = "https://example.org/qa/paused.pdf"
    store.ingest("wb", paused, b"paused fixture", "Пакеты ВБ", text={"Стр. 1": "Копия"})
    with store.LOCK:
        state = store.load()
        old = state["docs"][0]
        scenarios.EDITIONS["wb"] = old["hash"]
        old["date"] = "2026-12-14T09:00:00+03:00"
        store.commit(state)
    market.save_check(
        "wb",
        dict(
            date="2026-12-15T09:00:00+03:00",
            count=0,
            logs=[[paused, "HTTP 404"]],
            failed=[paused],
        ),
    )
    market.save_check(
        "wb",
        dict(
            date="2026-12-16T09:00:00+03:00",
            count=0,
            logs=[],
            pending=[("file", paused, "Пакеты")],
        ),
    )
    # The registry is fully readable, but a link on a page has expired.
    extra = "https://example.org/qa/expired.pdf"
    reason = collect.download_report("HTTP 404", "Нет документа")
    planned = roster.inventory({}, "sber")
    papers = [dict(url=item["url"]) for item in planned if item["kind"] == "file"]
    market.save_check(
        "sber",
        dict(
            date="2026-12-18T06:04:00+03:00",
            count=len(papers),
            files=papers,
            logs=[[extra, reason]],
            failed=[extra],
            attempts=[
                *[
                    dict(url=item["url"], kind=item["kind"], state="ok")
                    for item in planned
                ],
                dict(
                    url=extra,
                    kind="file",
                    state="error",
                    method="HTTP + Chromium",
                    reason=reason,
                ),
            ],
            press=[
                dict(
                    bank="sber",
                    source="Сбер",
                    url="https://www.sberbank.ru/ru/s_m_business/news/article?newsID=qa",
                    title="15 декабря 2026 Изменения в тарифах",
                    discoveredAt="https://www.sberbank.ru/ru/s_m_business/news",
                ),
                dict(
                    title="Банк запустил подбор ставки по накопительному счёту с помощью ИИ для физлиц",
                    url="https://example.org/news/innovation",
                    source="Тестовое СМИ",
                    rss=True,
                    date="2026-12-16T13:20:00+03:00",
                ),
                dict(
                    title="ЦБ уточнит комиссии за переводы бизнеса в цифровых рублях",
                    summary="Сроки пока не объявлены",
                    url="https://example.org/news/rules",
                    source="Тестовое СМИ",
                    rss=True,
                    date="2026-12-18T16:40:00+03:00",
                ),
                dict(
                    title="Банк и маркетплейс заключили соглашение о кредитовании",
                    url="https://example.org/news/partner",
                    source="Тестовое СМИ",
                    rss=True,
                    date="2026-12-17T17:20:00+03:00",
                ),
            ],
        ),
    )
    with store.LOCK:
        s = store.load("news", "sources")
        s["sources"].append(
            dict(
                kind="rss",
                bank="rss",
                name="Тестовое СМИ",
                url="https://example.org/feed",
            )
        )
        original = next(n for n in s["news"] if n["url"].endswith("/news/rules"))
        # In the full feed a tariff announcement behind several dozen
        # recent reviews must still lead the filtered 30-day brief.
        now = datetime.fromisoformat(store.now())
        s["news"].extend(
            dict(
                id=f"QA-review-{i:03}",
                source="Тестовый архив",
                title=f"Уточняется тема № {i:03}",
                date=now.isoformat(),
                observed=now.isoformat(),
                url=f"https://example.org/qa/review/{i}",
                topic="review",
                directions=[],
            )
            for i in range(45)
        )
        s["news"].append(
            dict(
                id="QA-next",
                bank="tbank",
                source="Т-Банк",
                title=f"С {now + timedelta(days=2):%d.%m.%Y} меняются комиссии по учебному пакету",
                date=(now - timedelta(days=1)).isoformat(),
                observed=(now - timedelta(days=1)).isoformat(),
                url="https://www.tbank.ru/business/news/qa-example/",
                topic="tariff",
                directions=["rko"],
            )
        )
        s["news"].extend(
            dict(
                id=f"QA-archive-{i:03}",
                source="Тестовый архив",
                title=f"Архивное сообщение № {i:03}",
                date="2026-01-02T09:00:00+03:00",
                observed="2026-01-02T11:00:00+03:00",
                url=f"https://example.org/qa/news/{i}",
                topic="ignore",
                directions=["deposit"] if i == 134 else [],
            )
            for i in range(135)
        )
        store.commit(s)
    market.save_check(
        "Тестовое СМИ",
        dict(
            date="2026-12-18T18:15:00+03:00",
            count=3,
            failed=[],
            logs=[["https://example.org/feed", "Выдача сменилась."]],
            rssWindow=dict(
                examined=3,
                new=3,
                changed=0,
                dated=0,
                unchanged=0,
                skipped=0,
                noOverlap=True,
            ),
        ),
    )
    market.save_check(
        "Тестовое СМИ",
        dict(
            date="2026-12-19T09:15:00+03:00",
            count=0,
            failed=[],
            logs=[["https://example.org/feed", "Прочитаны 3 записи."]],
            press=[
                dict(
                    title="ЦБ изменил комиссии за переводы бизнеса в цифровых рублях",
                    summary="Сроки опубликованы в сообщении регулятора",
                    url=original["url"],
                    source=original["source"],
                    date=original["date"],
                    rss=True,
                    rssPrior=rss_updates.version(original),
                )
            ],
            rssWindow=dict(
                examined=3, new=0, changed=1, dated=0, unchanged=2, skipped=0
            ),
        ),
    )
    # An optional tariff page started at the tail of the queue. It was
    # requested ahead of a generic product, but returned no readable text.
    first = "https://example.org/qa/help"
    other = "https://example.org/qa/product"
    terms = "https://example.org/qa/tariffs"
    remaining = ("product", other, "Сервисы")
    market.save_check(
        "mkb",
        dict(
            date="2026-12-17T06:04:00+03:00",
            logs=[],
            count=0,
            skipped=3,
            pending=[
                ("product", first, "Бизнес"),
                remaining,
                ("terms", terms, "Тарифы"),
            ],
        ),
    )
    blank = (
        "На странице нет доступного текста · Истекло время ожидания страницы в браузере"
    )
    market.save_check(
        "mkb",
        dict(
            date="2026-12-18T06:04:00+03:00",
            logs=[[terms, blank]],
            failed=[terms],
            count=0,
            skipped=1,
            pending=[remaining],
            pagePriority=dict(candidates=1, requested=1, promoted=1),
            attempts=[
                dict(url=first, kind="product", state="ok", method="HTTP"),
                dict(
                    url=terms,
                    kind="terms",
                    state="error",
                    reason=blank,
                    method="HTTP + Chromium",
                ),
            ],
        ),
    )
    timed_out = [f"https://example.org/qa/file-{n}.pdf" for n in range(3)]
    later = "https://example.org/qa/delayed.pdf"
    blank_pdf = "https://example.org/qa/empty.pdf"
    market.save_check(
        "hlynov",
        dict(
            date="2026-12-18T06:04:00+03:00",
            logs=[[u, "Тайм-аут"] for u in timed_out],
            failed=timed_out,
            count=1,
            files=[dict(url=blank_pdf, parseFailure="PdfTextMissing")],
            processingErrors=[[blank_pdf, "PdfTextMissing"]],
            skipped=1,
            pending=[("file", later, "Следующий сборник")],
            timeoutDeferred=[later],
            attempts=[
                dict(
                    url=u,
                    kind="file",
                    state="error",
                    reason="Тайм-аут",
                    method="HTTP + Chromium",
                )
                for u in timed_out
            ],
        ),
    )
    address = "https://example.org/qa/terms.pdf"
    market.save_check(
        "tochka",
        dict(
            date="2026-12-14T18:06:37+03:00",
            logs=[],
            files=[dict(url=address)],
            count=1,
        ),
    )
    market.save_check(
        "tochka",
        dict(
            date="2026-12-18T06:04:00+03:00",
            logs=[[address, "HTTP 403"]],
            count=0,
            failed=[address],
            skipped=1,
            pending=[("file", "https://example.org/qa/next.pdf", "Следующий документ")],
            attempts=[
                dict(
                    url="https://example.org/qa/news",
                    kind="press",
                    storyLinks=0,
                    state="ok",
                    method="HTTP",
                )
            ],
        ),
    )

    with store.LOCK:
        s = store.load()
        s["events"] = [
            dict(
                id=code,
                kind="Новое предложение",
                bank="tbank",
                date=store.now(),
                title=title,
                url="https://www.tbank.ru/business/" + code + "/",
            )
            for code, title in (
                ("promo", "РЕКЛАМА Банковская карта"),
                ("new-overdraft", "Овердрафт для ИП"),
            )
        ]
        store.commit(s)
    ref_url = next(iter(supplement.HELP))
    ref = supplement.extract(
        "modul",
        ref_url,
        "<h1>Комиссия за обслуживание</h1><p>Дата обновления публикации: 16 января 2024. Пример справки об оплате.</p>",
    )
    now = datetime.fromisoformat(store.now())
    for elapsed, result in [(2, "ok"), (1, "error")]:
        stamp = (now - timedelta(hours=elapsed)).isoformat()
        market.save_check(
            "modul",
            dict(
                date=stamp,
                count=0,
                logs=[],
                references=[ref] if result == "ok" else [],
                attempts=[
                    dict(
                        url=ref_url,
                        kind="page",
                        state=result,
                        at=stamp,
                        reason="HTTP 403" if result == "error" else "",
                    )
                ],
            ),
        )
    seed_product_gap()
    market.publish()
    seed_bundle()


def seed_bundle():
    from io import BytesIO
    from zipfile import ZipFile

    def pack(content):
        buf = BytesIO()
        with ZipFile(buf, "w") as out:
            for name, body in content.items():
                out.writestr(name, body)
        return buf.getvalue()

    text = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        + "".join(
            f"<w:p><w:r><w:t>Расчётный период номер {i}. Проверка вложения.</w:t></w:r></w:p>"
            for i in range(1, 16)
        )
        + "</w:body></w:document>"
    )
    docx = pack({"word/document.xml": text})
    store.ingest(
        "rshb",
        "https://www.rshb.ru/api/v1/storage/12121212-1212-1212-1212-121212121212/attachment",
        pack({"docs/contact.docx": docx, "skip.doc": b"unused"}),
        "Учебные приложения к договору",
        capture={"observed": store.now()},
    )


def seed_portfolios():
    """Two controlled observations in the throwaway browser store, never on staging."""
    from datetime import date, timedelta

    from app import profiles
    from app import rko_history as archive

    today = date.fromisoformat(store.now()[:10])
    with store.LOCK:
        s = store.load()
        catalogue = s[archive.OFFERS] = {}
        days = s[archive.CALENDAR] = {}
        current_doc = next(d for d in s["docs"] if d["bank"] == "alfa")
        for i in (0, 1):
            day = (today - timedelta(days=1 - i)).isoformat()
            keys = []
            rows = [
                ("alfa", "Базовый", 1000 + i * 200),
                ("sber", "Старт", 900 + i * 50),
                ("tbank", "Рост", 1100 + i * 50),
                ("vtb", "Оптима", 1000),
            ]
            if i:
                rows.append(("alfa", "Быстрое развитие", 950))
            else:
                rows.append(("tochka", "Первые шаги", 870))
            for bank, name, amount in rows:
                addon = "Альфа-платежи" if name == "Быстрое развитие" else ""
                id = store.uid()
                costs = {
                    k: str(
                        amount - (50 if addon else 0)
                        if k == "monthly"
                        else 50
                        if addon and k == "subscription"
                        else 0
                    )
                    for k in profiles.LABELS
                }
                catalogue[id] = dict(
                    bank=bank,
                    segment="ИП",
                    access="all",
                    plan=name,
                    addon=addon,
                    costs=costs,
                    total=str(amount),
                    limits={},
                    note="Синтетический пример для проверки графика.",
                    estimate=False,
                    evidence=[
                        dict(
                            id=current_doc["id"],
                            hash=current_doc["hash"],
                            title="Демонстрационный документ",
                            areas=["Москва", "Казань"],
                            start=(today - timedelta(days=5)).isoformat(),
                            end="",
                            received=day,
                            locs=["Стр. 1"],
                        )
                    ],
                )
                keys.append(id)
            days[day] = dict(
                observed=day + "T09:30:00+03:00",
                inputs=dict(ip0=archive.BUILTINS["ip0"]),
                refs={"ip0": keys},
                warnings={},
                local=[],
            )
        store.commit(s)


def run(personal=False):
    # This process must never pick up a developer's database or paid provider.
    config.read_env = lambda: None
    for env in tuple(os.environ):
        if env.startswith(("RADAR_", "POLZA_", "AGENT_")) or env in (
            "DATABASE_URL",
            "TARIFF_DATA",
        ):
            del os.environ[env]
    password = secrets.token_hex(12)
    os.environ.update(
        RADAR_ENV="test",
        RADAR_BUILD="browser-ci",
        RADAR_VERSION="1.0.0-dev",
        RADAR_WORKER="external",
        RADAR_HASH=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
        POLZA_DAILY_LIMIT="0",
    )
    with tempfile.TemporaryDirectory() as directory, socket.socket() as sock:
        store.ROOT = Path(directory)
        if personal:
            import json
            import re

            from cryptography.fernet import Fernet

            from app import access_transition, mcp_reader, model_gateway
            from asr.server import Service

            class FakeSpeech:
                calls = 0

                def transcribe(self, pcm):
                    self.calls += 1
                    if not any(pcm) or self.calls > 1:
                        return ""
                    return "Каждое утро в 08:30 сравни депозиты Сбера и ВТБ на 2,5 млн рублей на 45 дней в таблице"

            voice_key = secrets.token_hex(32)
            speech = Service(("127.0.0.1", 0), FakeSpeech(), voice_key)
            threading.Thread(target=speech.serve_forever, daemon=True).start()
            os.environ.update(
                RADAR_ASR_URL=f"http://127.0.0.1:{speech.server_port}",
                RADAR_ASR_TOKEN=voice_key,
            )

            def synthetic(url, key, body):
                if (
                    url != "https://mock.example.org/v1/chat/completions"
                    or key != "fixture-model-key"
                ):
                    raise AssertionError("Неизвестное подключение")
                messages = body["messages"]
                if "tools" in body:
                    value = re.search(r"code ([a-f0-9]+)", messages[0]["content"])[1]
                    msg = dict(
                        role="assistant",
                        tool_calls=[
                            dict(
                                type="function",
                                id="demo",
                                function=dict(
                                    name="check_signal",
                                    arguments=json.dumps(dict(code=value)),
                                ),
                            )
                        ],
                    )
                else:
                    reply = json.loads(messages[-1]["content"])
                    msg = dict(
                        role="assistant",
                        content=json.dumps(dict(result="ok", marker=reply["marker"])),
                    )
                return dict(choices=[dict(message=msg)], usage=dict(total_tokens=22))

            def allowed_source(link):
                assert link.endpoint == "https://mock.example.org/mcp"
                assert link.key.get_secret_value() == "fixture-mcp-only"
                assert link.target == "radar://test/forecast"
                return ["Сводка команды для тестовой проверки доступа"]

            mcp_reader.fetch = allowed_source
            model_gateway.post_json = synthetic
            os.environ["RADAR_VAULT_KEY"] = Fernet.generate_key().decode()

            os.environ.update(RADAR_ACCESS="personal", RADAR_BUILD="personal-ci")
            access_transition.migrate("owner", "Администратор", password)
            seed_site_edit()
            content = "Переводы физическим лицам сверх лимита по пакету Контроль"
            store.ingest(
                "alfa",
                "https://alfabank.ru/sme/fixture/skills.pdf",
                content.encode(),
                "Сборник для контрольной задачи",
                text={"Стр. 1": "Оглавление", "Стр. 2": content},
            )
        else:
            seed()
        seed_portfolios()
        from app.main import app

        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", access_log=False)
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            until = time.monotonic() + 20
            while not server.started and time.monotonic() < until:
                time.sleep(0.1)
            assert server.started
            env = dict(os.environ, RADAR_QA_URL=url, RADAR_QA_PASSWORD=password)
            if not env.get("CHROMIUM"):
                env["CHROMIUM"] = subprocess.check_output(
                    [
                        "node",
                        "-e",
                        "console.log(require('playwright').chromium.executablePath())",
                    ],
                    text=True,
                ).strip()
            Path(".local/reports").mkdir(exist_ok=True, parents=True)
            for cmd in (
                [["node", "tests/access.mjs"]]
                if personal
                else [
                    [sys.executable, "-m", "qa.collector_smoke"],
                    ["node", "tests/application.mjs"],
                    ["qa/browser/.venv/bin/python", "qa/browser/scenario.py"],
                    ["qa/browser/.venv/bin/python", "qa/browser/restore.py"],
                ]
            ):
                subprocess.run(cmd, env=env, check=True, timeout=120)
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            if personal:
                speech.shutdown()
                speech.server_close()
        if personal:
            assert speech.decoder.calls == 2


if __name__ == "__main__":
    run()
    run(personal=True)
