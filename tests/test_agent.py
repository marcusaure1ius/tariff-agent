from datetime import datetime
from io import BytesIO

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import agent, collect, jobs, main, store
from app.documents import SERVICES, extract, parse_amount, service


@pytest.fixture(autouse=True)
def temporary_data(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    for k in ["AGENT_MODEL", "CF_ACCOUNT_ID"]:
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def client():
    with TestClient(main.app, headers={"X-Tariff": "local"}) as session:
        yield session


def book(amount):
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.title = "Пакет"
    sheet.append(["Операция", "Рубли"])
    sheet.append(["Комиссия за обслуживание расчётного счета", amount])
    file = BytesIO()
    wb.save(file)
    return file.getvalue()


def test_full_flow(client):
    def upload(bank, blob):
        return client.post(
            "/api/upload",
            data={
                "bank": bank,
                "plan": "Тест",
                "region": "Москва",
                "segment": "ЮЛ",
                "start": "2026-01-01",
            },
            files={"file": ("Тариф.xlsx", blob)},
        ).json()

    def state():
        return client.get("/api/state").json()

    def confirm():
        d = state()["docs"][0]
        row = d["rows"][0]
        assert row["loc"] == "Пакет · строка 2"
        assert row["service"] == "monthly"
        assert client.post("/api/approve/" + d["id"], json=row).status_code == 200
        assert client.post("/api/approve/" + d["id"], json=row).status_code == 409

    blob = book(790)
    upload("alfa", blob)
    assert upload("alfa", blob)["message"] == "Без изменений"
    assert len(state()["docs"]) == 1 and not state()["rows"]
    confirm()
    upload("sber", book("690 ₽"))
    confirm()
    assert len(state()["rows"]) == 2
    assert (
        client.post("/api/ask", json={"text": "Где дешевле Альфы?"}).json()["rows"][0][
            "amount"
        ]
        == 690
    )
    upload("sber", book(810))
    assert state()["docs"][0]["changed"] == ["Пакет · строка 2"]
    assert len(state()["rows"]) == 2 and not state()["history"]
    confirm()
    change = state()["history"][0]
    assert (change["before"], change["amount"]) == (690, 810)
    assert client.get("/api/file/" + change["previous"]).content.startswith(b"PK")
    assert (
        client.get("/api/text/" + change["doc"])
        .json()["Пакет · строка 2"]
        .endswith("810")
    )


def test_block_fake_evidence(client):
    store.ingest("alfa", "upload:file", book(100), "file")
    doc = store.load()["docs"][0]
    payload = dict(
        service="monthly",
        plan="тест",
        loc="Пакет · строка 2",
        quote="подмена",
        amount=0,
    )
    assert client.post("/api/approve/" + doc["id"], json=payload).status_code == 422
    assert not store.active_rows(store.load())


def test_schedule(client):
    assert (
        client.post("/api/schedule", json=dict(days=[0], time="25:00")).status_code
        == 422
    )
    assert (
        client.post("/api/schedule", json=dict(days=[0], time="09:30")).status_code
        == 200
    )
    for d, h, m in [(14, 9, 29), (14, 9, 30), (14, 10, 0), (15, 12, 0), (21, 15, 0)]:
        jobs.tick(datetime(2026, 12, d, h, m, tzinfo=store.TZ))
    assert [j["scheduled"] for j in store.load()["jobs"]] == [
        "2026-12-21",
        "2026-12-14",
    ]


def test_documents():
    html = '<a href="/rko.xlsx">Сборник тарифов</a><a href="/links/tariffs/a/">Тарифы</a><a href="https://other.ru/tariff.pdf">Тарифы</a><a href="/promo.pdf">Акция</a>'
    assert [x[1] for x in collect.discover(html, "https://bank.ru", ["bank.ru"])] == [
        "https://bank.ru/rko.xlsx",
        "https://bank.ru/links/tariffs/a/",
    ]
    assert not collect.trusted("https://badbank.ru/", ["bank.ru"])
    assert not collect.trusted("http://bank.ru/", ["bank.ru"])
    assert store.source_key(
        "https://tochka.com/links/tariffs/test/update-20261201/"
    ) == store.source_key("https://tochka.com/links/tariffs/test/update-20261001/")


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Комиссия за обслуживание счета", "monthly"),
        ("Ведение счёта", "monthly"),
        ("Платёж в другой банк", "payment"),
        ("Перевод физлицу в другой банк", None),
        ("Обслуживание карты", None),
        ("Открытие счёта", "opening"),
        ("Внесение наличных", "cash"),
        ("Снятие наличных", "withdraw"),
    ],
)
def test_mapping(title, expected):
    assert service(title) == expected


def test_rates():
    assert parse_amount("обычно 1 990 ₽ или бесплатно", "monthly") is None
    assert parse_amount("0,5% + 50 ₽", "cash") is None
    assert parse_amount("0,5%", "monthly") is None
    assert parse_amount("0,5%", "cash") == 0.5
    assert parse_amount("490 ₽ в год", "monthly") is None
    assert parse_amount("1 990 ₽ в месяц", "monthly") == 1990
    assert parse_amount("Бесплатно", "monthly") == 0
    rows = extract(
        "ozon",
        {
            "Стр. 5": "Начальный Основной Продвинутый PRO\nИП бесплатно 1 ₽ в месяц 2 ₽ в месяц 3 ₽ в месяц\nюридического лица бесплатно 7 ₽ в месяц 8 ₽ в месяц 9 ₽ в месяц"
        },
    )
    assert [r["amount"] for r in rows] == [0, 7, 8, 9]


def test_news(monkeypatch):
    assert collect.rules("Банк повысил комиссии для ИП") == "tariff"
    assert collect.rules("Сбер запустил сервис для малого бизнеса") == "product"
    assert collect.rules("Комиссии для владельцев личных карт банка") == "ignore"
    assert collect.rules("Банк и предприниматели обсудили сотрудничество") == "review"
    rss = b'<rss version="2.0"><channel><item><title>x</title><link>https://tass.ru/a</link></item><item><title>x</title><link>https://tass.ru/a</link></item></channel></rss>'
    monkeypatch.setattr(collect, "fetch", lambda *args: (rss, ""))
    seen = set()
    assert len(collect.read_news("test", "https://tass.ru/rss", seen)) == 1
    assert not collect.read_news("test", "https://tass.ru/rss", seen)


def test_clef_contract(monkeypatch):
    import httpx

    monkeypatch.setenv("CF_ACCOUNT_ID", "test")
    monkeypatch.setenv("CF_API_TOKEN", "test")

    def send(url, **kw):
        assert kw["json"]["questions"]["topic"]["type"] == "choice"
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "result": {
                    "answers": {"topic": {"choice": "product", "confidence": 0.55}}
                }
            },
        )

    monkeypatch.setattr(collect.httpx, "post", send)
    assert collect.classify("тест") == ("review", "Clef")


def sample_rates():
    # Entire set is synthetic, intentionally isolated from collected documents.
    profiles = [
        ("alfa", "Бизнес-старт", 990, 39, 0, 0.2, 1.5),
        ("sber", "Лёгкий старт", 790, 49, 0, 0.3, 1.8),
        ("tbank", "Простой", 590, 59, 0, 0.15, 1.6),
        ("tochka", "Начало", 890, 50, 0, 0.25, 1.7),
        ("vtb", "Всё по делу", 1190, 35, 0, 0.1, 1.2),
        ("psb", "Оптимум", 1290, 29, 500, 0.35, 1.9),
        ("ozon", "Основной", 690, 45, 0, 0.2, 1.5),
        ("wb", "Старт", 490, 55, 0, 0.45, 2),
        ("modul", "Оптимальный", 1090, 30, 0, 0.22, 1.4),
        ("raif", "Оптимум", 1490, 25, 0, 0.1, 1.1),
    ]
    rows = []
    for bank, plan, *values in profiles:
        for key, val in zip(SERVICES, values):
            label = (
                SERVICES[key][0]
                if key != "monthly" or bank == "alfa"
                else "Комиссия за обслуживание расчётного счёта"
            )
            rows.append(
                dict(
                    bank=bank,
                    plan=plan,
                    service=key,
                    amount=val,
                    loc="Учебный пример",
                    quote=f"{label} · {val} {SERVICES[key][1]}",
                )
            )
    history = []
    for bank, key, old, date in [
        ("tbank", "monthly", 490, 14),
        ("sber", "payment", 59, 14),
        ("tochka", "cash", 0.15, 13),
        ("vtb", "monthly", 1390, 12),
        ("psb", "withdraw", 1.5, 11),
        ("ozon", "payment", 49, 10),
    ]:
        row = next(r for r in rows if r["bank"] == bank and r["service"] == key)
        history.append(dict(**row, before=old, date=f"2026-12-{date}T10:00:00+03:00"))
    news = [
        dict(
            title=title,
            source="Пример",
            topic=topic,
            date=f"2026-12-{14 - i}T09:00:00+03:00",
            model="Демо",
        )
        for i, (topic, title) in enumerate(
            [
                ("product", "Точка запустила сервис для работы с маркетплейсами"),
                ("tariff", "Сбер снизил комиссию за платежи для малого бизнеса"),
                ("product", "ВТБ предложил предпринимателям онлайн-факторинг"),
                ("review", "Банки расширяют программы поддержки предпринимателей"),
                ("ignore", "Изменились условия вкладов для частных клиентов"),
            ]
        )
    ]
    return dict(rows=rows, history=history, news=news)


def test_questions(client):
    rows = agent.answer("У кого дешевле Альфы?", sample_rates())["rows"]
    assert len(rows) == 5 and all(r["amount"] < 990 for r in rows)
    assert (
        agent.answer("Сколько стоит платёж в Т-Банке?", sample_rates())["rows"][0][
            "bank"
        ]
        == "tbank"
    )
    assert "rows" not in agent.answer("У кого дешевле Альфы?", dict(rows=[]))
    assert (
        client.post(
            "/api/suggest", json={"quote": "Плата за обслуживание счета"}
        ).json()["service"]
        == "monthly"
    )


def test_local_documents():
    from pathlib import Path

    files = list(Path("data/files").glob("*.pdf"))
    import pypdfium2

    from app.documents import read_file

    buf = BytesIO()
    with pypdfium2.PdfDocument.new() as doc:
        doc.new_page(600, 800).close()
        doc.save(buf)
    fmt, pages = read_file(buf.getvalue())
    assert fmt == "pdf" and pages == {"Стр. 1": ""}
    if files:
        fmt, pages = read_file(files[0].read_bytes())
        assert fmt == "pdf" and pages


def test_strands_typed_output(monkeypatch):
    from strands.models.openai import OpenAIModel

    for k in ("AGENT_API_KEY", "AGENT_MODEL", "AGENT_BASE_URL"):
        monkeypatch.setenv(k, "test")

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        name = tool_specs[0]["name"]
        yield {"messageStart": {"role": "assistant"}}
        yield {
            "contentBlockStart": {
                "start": {"toolUse": {"toolUseId": "example", "name": name}},
                "contentBlockIndex": 0,
            }
        }
        yield {
            "contentBlockDelta": {
                "delta": {
                    "toolUse": {
                        "input": '{"service":"monthly","reason":"Плата за месяц"}'
                    }
                },
                "contentBlockIndex": 0,
            }
        }
        yield {"contentBlockStop": {"contentBlockIndex": 0}}
        yield {"messageStop": {"stopReason": "tool_use"}}

    monkeypatch.setattr(OpenAIModel, "stream", stream)
    result = agent.suggest("Стоимость обслуживания р/с в месяц")
    assert result.service == "monthly" and result.reason == "Плата за месяц"
