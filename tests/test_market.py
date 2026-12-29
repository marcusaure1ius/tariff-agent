from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from strands_evals.evaluators import Equals
from strands_evals.types.evaluation import EvaluationData

from app import (
    alfa,
    browser,
    collect,
    documents,
    extraction,
    feed,
    jobs,
    market,
    polza,
    store,
    terms,
)


def add(amount, start="2026-01-01", text=None, extra=b""):
    content = text or f"Ведение счёта {amount} руб."
    store.ingest(
        "alfa",
        "https://alfabank.ru/tariff.pdf",
        content.encode() + extra,
        "РКО",
        "Основной",
        text={"Стр. 1": content},
        profile=dict(segment="ЮЛ", region="Москва", start=start),
    )
    d = store.load()["docs"][0]
    return d, d["rows"][0]


def test_future_alias_and_reissue():
    d, r = add(900)
    store.approve(d["id"], r["id"], {})
    d, new = add(920, "2030-01-01")
    s = store.load()
    assert new["matched"] and new["approved"] and new["auto"]
    assert store.active_rows(s, "2028-01-01")[0]["amount"] == 900
    assert store.active_rows(s, "2030-01-01")[0]["amount"] == 920
    assert len(s["history"]) == 1
    add(920, "2030-01-01", extra=b"pdf-layout")
    assert len(store.load()["history"]) == 1
    market.save_check("alfa", dict(failed=["x"], count=0, logs=[]))
    assert store.active_rows(store.load(), "2030-01-01")[0]["amount"] == 920


def test_missing_profile_unknown_and_rejection():
    d, r = add(50)
    with pytest.raises(ValueError):
        store.approve(d["id"], r["id"], dict(amount=5200))
    store.approve(d["id"], r["id"], {})
    d, r = add(55, "")
    assert not r["approved"]
    store.approve(d["id"], r["id"], dict(action="reject"))
    assert store.active_rows(store.load(), "2027-01-01")[0]["amount"] == 50
    assert not store.load()["history"]


@pytest.mark.parametrize(
    "change",
    [
        dict(region="Казань"),
        dict(segment="ИП"),
        dict(region=""),
        dict(start=""),
        dict(period="неделя"),
        dict(unit="%"),
        dict(limit=1),
        dict(individual=True),
        dict(exception="только новым"),
        dict(service="card"),
        dict(tiers=[{"fixed": 100}]),
    ],
)
def test_compatible(change):
    _, r = add(100)
    assert terms.comparable(r, r)
    assert not terms.comparable(r, dict(r, **change))


def test_tiers_and_individual():
    p = {
        "Стр. 1": "АЛЬФА-БАНК Пакет услуг «Тест» (редакция от 13.11.2026 г.)",
        "Стр. 7": "объем зачисленных средств\n1.3.19.1.Ежемесячное обслуживание (при неавансовой форме оплаты)\nдо 1 000 000 включительно 0 руб.\nсвыше 1 000 000 990 руб. За счет",
    }
    r = list(alfa.rows(p))[0]
    assert (
        r["amount"] is None
        and r["tiers"][1]["fixed"] == 990
        and r["tiers"][0]["upper"] == 1000000
    )
    assert not r.get("start") and terms.verified_numbers(r, r["quote"])
    row = terms.prepare(
        dict(
            service="card",
            approved=False,
            amount=20,
            quote="при отсутствии индивидуальной тарификации 20 руб.",
        ),
        {},
    )
    assert row["amount"] == 20 and not row["individual"]
    with pytest.raises(ValueError):
        extraction.Tier(minimum=300, maximum=100)


def test_news_is_not_a_rate():
    s = store.load()
    feed.merge(
        s,
        [
            dict(
                url="https://example.ru/" + k,
                bank="alfa",
                title="Альфа-Банк меняет комиссию для ИП с 5 марта 2025 года",
            )
            for k in ("a", "b")
        ],
    )
    assert len(s["news"]) == 2 and sum(bool(n.get("duplicate")) for n in s["news"]) == 1
    assert (
        not store.active_rows(s)
        and not market.digest(s, datetime(2026, 1, 1, tzinfo=store.TZ))["news"]
    )


def test_atomic_limit(monkeypatch):
    monkeypatch.setenv("POLZA_DAILY_LIMIT", "1")

    def reserve(i):
        try:
            return polza.reserve("test", 0.25, "unit")
        except polza.BudgetError:
            return None

    with ThreadPoolExecutor(8) as pool:
        ids = [t for t in pool.map(reserve, range(18)) if t]
    assert len(ids) == 4
    polza.settle(ids[0], 0.1, "ok")
    assert polza.report()["reserved"] == 0.75
    assert not reserve(0)


def test_recovery_and_digest_dedup(monkeypatch):
    dt = datetime(2026, 12, 14, 9, tzinfo=store.TZ)
    jobs.tick(dt)
    jobs.tick(dt)
    s = store.load()
    assert len(s["jobs"]) == len(s["digests"]) == 1 and s["digests"][0]["partial"]
    j = s["jobs"][0]
    jobs.update(j["id"], status="running", done=j["keys"][:-1])
    seen = []
    monkeypatch.setattr(jobs, "run_one", lambda k: seen.append(k))
    monkeypatch.setattr(store, "now", lambda: dt.isoformat())
    monkeypatch.setattr(market, "publish", lambda **kw: None)
    jobs.execute(j["id"])
    assert seen == j["keys"][-1:]


@pytest.mark.parametrize(
    "url",
    [
        "http://bank.ru",
        "https://user@bank.ru",
        "https://localhost",
        "https://bank.ru:8100/",
    ],
)
def test_block_nonpublic(url):
    assert not browser.valid_url(url)


def test_split_no_loss():
    parts = extraction.split(dict(image=False), "a" * 1300)
    assert parts[0]["stop"] >= parts[1]["offset"] and parts[-1]["stop"] == 1300


def test_synthetic_extraction_and_news_strands():
    # 200 tariff lines and 200 titles. Template regression suite, not a held-out market sample.
    fees = [
        ("Ведение счёта", "monthly", "₽"),
        ("Платёж в другой банк", "payment", "руб."),
        ("Внесение наличных", "cash", "%"),
        ("Снятие наличных", "withdraw", "%"),
        ("Открытие счёта", "opening", "₽"),
    ]
    headlines = [
        ("Банк меняет лимит для ИП", "tariff"),
        ("Банк запускает эквайринг для малого бизнеса", "product"),
        ("Новое предложение по ипотеке для семей", "ignore"),
        ("Тарифы сотового оператора для школьников", "ignore"),
        ("Банк обсудил РКО для бизнеса", "review"),
    ]
    for i in range(40):
        for title, service, unit in fees:
            n = (i + 1) / 10 if unit == "%" else i * 55
            quote = f"{title} {n} {unit}"
            assert documents.service(quote) == service
            assert documents.parse_amount(quote, service) == n
        for title, expected in headlines:
            text = f"{title} · выпуск {i + 1}"
            result = Equals().evaluate(
                EvaluationData(
                    input=text,
                    expected_output=expected,
                    actual_output=collect.rules(text),
                )
            )
            assert result[0].test_pass


def test_official_news_context():
    item = dict(
        bank="alfa",
        url="https://alfabank.ru/sme/news/123",
        title="Новые условия по расчётным счетам",
    )
    assert (
        feed.contextual(item, dict(topic="review", event="tariff"))["topic"] == "tariff"
    )
    assert (
        feed.contextual(dict(item, title="Что такое тарифы"), dict(topic="review"))[
            "topic"
        ]
        == "review"
    )
    assert (
        feed.contextual(
            dict(item, url="https://alfabank.ru/news/123", title="Изменение тарифов"),
            dict(topic="tariff"),
        )["topic"]
        == "review"
    )
    assert (
        feed.contextual(dict(item, rss=True), dict(topic="review"))["topic"] == "review"
    )
