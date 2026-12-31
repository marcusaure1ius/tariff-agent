from collections import Counter
from urllib.parse import quote

import pytest

from app import crawl, link_order, observations

BASE = "https://example.org/"


def source(n, focus=False):
    kind = "terms" if focus else "product"
    return [kind, BASE + "business/" + str(n), "Условия" if focus else "Продукт"]


def scheduled(pending, roots, limit):
    pages = dict.fromkeys(roots, "page")
    for kind, u, _ in pending:
        if kind != "file":
            pages.setdefault(u, kind)
    return link_order.order(pages, set(roots), pending, limit)


@pytest.mark.parametrize(
    "url,title,selected",
    [
        ("business/new", "Тарифы 2027", True),
        ("business/one", "Условия РКО", True),
        ("plans/Депозит", "Сроки", True),
        ("business/" + quote("копилка"), "Подробнее", True),
        ("business/overnight", "На ночь", True),
        ("business/rko/other", "", True),
        ("business/other", "Проценты на остаток", True),
        ("products/other", "Бизнес-парковка", False),
        ("other?bank=deposit#tarif", "Открыть счёт", False),
        ("account", "Получить карту", False),
    ],
)
def test_hints_use_caption_and_path_only(url, title, selected):
    url = "https://tarif.example.org/" + url
    assert link_order.pertinent("product", url, title) is selected
    assert link_order.pertinent("terms", url, title)
    for kind in ("file", "press", "page", "catalog"):
        assert not link_order.pertinent(kind, url, title)


def test_deep_link_after_many_product_pages_moves_early_and_preserves_backlog():
    roots = [BASE + f"root-{i}" for i in range(7)]
    pending = [source(i, i in (77, 109, 222)) for i in range(275)]
    plan = scheduled(pending, roots, 12)
    urls = [u for u, _ in plan.entries]
    assert urls[:7] == roots
    assert urls[7:12] == [pending[i][1] for i in (0, 1, 2, 77, 109)]
    assert urls[12:] == [
        r[1] for i, r in enumerate(pending) if i > 2 and i not in (77, 109)
    ]
    assert plan.summary(set(urls[:12])) == {
        "candidates": 3,
        "promoted": 2,
        "requested": 2,
    }
    assert plan.summary(set(urls[:11]))["promoted"] == 1


def test_continuous_arrivals_cannot_starve_old_links_or_displace_registrations():
    roots = [BASE + "primary", BASE + "catalog"]
    pending = [source(i) for i in range(23)]
    originals = {r[1] for r in pending}
    counts = Counter()
    for turn in range(12):
        pending.extend(source(f"{turn}-{i}", True) for i in range(8))
        plan = scheduled(pending, roots, 6)
        urls = [u for u, _ in plan.entries]
        assert urls[:2] == roots
        assert urls[2:4] == [p[1] for p in pending[:2]]
        assert len(set(urls)) == len(urls) == len(pending) + len(roots)
        counts.update(urls[2:6])
        pending = [r for r in pending if r[1] not in urls[:6]]
    assert {counts[u] for u in originals} == {1}


@pytest.mark.parametrize("capacity", range(1, 18))
def test_unchanged_page_budget_and_no_special_treatment_for_file_or_registered_url(
    capacity,
):
    roots = [BASE + "primary", BASE + "press"]
    pending = [
        source(0),
        ["file", BASE + "book.pdf", "Тарифы"],
        ["terms", roots[0], "Сборник"],
        source(1),
        source(2, True),
        ["product", BASE + "money", "Накопительный счёт"],
    ]
    plan = scheduled(pending, roots, capacity)
    urls = [u for u, _ in plan.entries]
    assert Counter(urls) == Counter(roots + [pending[i][1] for i in (0, 3, 4, 5)])
    assert not (set(roots) & plan.candidates)
    if capacity <= 2:
        assert urls[0] == pending[0][1] and not plan.promoted
    else:
        assert urls[:3] == [*roots, pending[0][1]]
        assert len(plan.promoted) <= (capacity - 2) // 2


def test_page_budget_sends_selected_urls_once_and_does_not_claim_success(monkeypatch):
    primary = BASE + "catalog"
    pending = [source(i, i in (11, 15)) for i in range(20)]
    pending[19][1] = "https://other.invalid/rko"
    state = dict(
        sources=[dict(bank="demo", name="demo", url=primary, kind="terms")],
        checks={"demo": dict(pending=pending)},
    )
    calls = []

    def visit(u, domains):
        calls.append(u)
        if u == pending[11][1]:
            raise ValueError("HTTP 403")
        return b"<main>Public page</main>", u

    def render(self, u, *args):
        if u == pending[11][1]:
            raise ValueError("Chromium HTTP 403")
        return "<p>ok</p>", u, {}

    monkeypatch.setattr(crawl, "fetch_retry", visit)
    monkeypatch.setattr(crawl.Browser, "visit", render)
    monkeypatch.setenv("CRAWL_PAGES", "5")
    got = crawl.collect("demo", state, lambda *a: pytest.fail("unexpected file"))
    assert calls == [primary, *(pending[i][1] for i in (0, 1, 11, 15))]
    assert got["pagePriority"] == dict(candidates=2, requested=2, promoted=2)
    assert got["failed"] == [pending[11][1]]
    assert got["pending"] == [
        row for i, row in enumerate(pending) if i not in (0, 1, 11, 15, 19)
    ]
    got["date"] = "2026-12-30T15:00:00+03:00"
    observations.update(got, state["checks"]["demo"], is_feed=False, tables=0)
    assert got["followUp"] == dict(
        previous=20, requested=4, retained=15, removed=1, added=0, waiting=15
    )
    assert {a["url"] for a in got["attempts"] if a["state"] == "error"} == {
        pending[11][1]
    }


@pytest.mark.parametrize("slots", [2, 3, 4, 5, 6, 7])
def test_two_kinds_share_priority_without_reordering_the_tail(slots):
    pending = [source(i) for i in range(10)]
    pending.extend([["product", BASE + f"deposits/{n}", "Бизнес"] for n in range(10)])
    pending.extend([source(30 + n, True) for n in range(4)])
    plan = scheduled(pending, [BASE], slots + 1)
    urls = [u for u, _ in plan.entries[1:]]
    assert urls[: slots - slots // 2] == [r[1] for r in pending[: slots - slots // 2]]
    assert pending[20][1] in urls[:slots]
    if slots >= 4:
        assert pending[10][1] in urls[:slots]
    assert urls[slots:] == [p[1] for p in pending if p[1] not in urls[:slots]]
