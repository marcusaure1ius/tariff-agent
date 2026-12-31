"""Offline snapshots must retain the same source and date distinctions as the live app."""

from datetime import date, timedelta

from test_bspb_rules import entry, materials, projection
from test_editions import DAY, blob, observation
from test_sber_reserve import DOCUMENT, SERVICE

from app import bspb_rules, business_balances, placement_terms, sources
from qa import candidate, editions, quality


def original(root, kind, url, raw, *, day=DAY):
    return quality.Related(url=url, digest=blob(root, raw), observed=day, format=kind)


def primary(ref, *others):
    return quality.Source(
        **ref.model_dump(), locator="*", region="", segment="", related=list(others)
    )


def test_exact_registry_row_survives_an_offline_terms_capture(tmp_path):
    raw = projection([entry()], raw=True).encode()
    ref = original(tmp_path, "html", bspb_rules.REGISTER, raw)
    m = editions.placement_input("bspb", ref, raw)
    assert m.kind == "page"
    assert m.attempt["url"] == m.url == bspb_rules.REGISTER
    assert bspb_rules.REGISTRY_ROW in m.blocks[bspb_rules.PANEL].splitlines()
    # The same markup on a product page is not a dated registry.
    other = ref.model_copy(update={"url": bspb_rules.SERVICE})
    assert (
        bspb_rules.REGISTRY_ROW
        not in editions.placement_input("bspb", other, raw).blocks[bspb_rules.PANEL]
    )


def test_interest_uses_the_actual_html_snapshot_without_borrowing_application_date(
    tmp_path, monkeypatch
):
    appendix, full, _, grid = materials()
    a = original(tmp_path, "document", bspb_rules.APPENDIX, b"appendix")
    b = original(tmp_path, "document", bspb_rules.RULES, b"rules")
    register = original(
        tmp_path, "html", bspb_rules.REGISTER, projection([entry()], raw=True).encode()
    )
    # The document text fixtures replace the PDF decoder only.
    monkeypatch.setattr(placement_terms, "BSPB", a.digest)
    monkeypatch.setattr(bspb_rules, "DIGEST", b.digest)

    def pdf(data):
        doc = {b"appendix": appendix, b"rules": full}[data]
        return editions.Pages("pdf", doc.blocks, {})

    monkeypatch.setattr(editions, "document", pdf)
    html = (
        "<main><h1>Налоговая копилка</h1><p>"
        + grid.blocks[bspb_rules.PANEL]
        + "</p></main>"
    )
    page = original(tmp_path, "html", bspb_rules.SERVICE, html.encode())
    source = primary(a, b, register, page)
    result = candidate.infer(observation(source, product="tax"), tmp_path)
    assert [f.number for f in result.facts] == [0, 2, 3, 0]
    assert all(
        f.unit == "% годовых" and not f.auto and f.start is None for f in result.facts
    )
    assert all(f.anchor == page.digest[:12] + " · На сайте банка" for f in result.facts)
    assert not candidate.infer(
        observation(primary(a, b, register), product="tax"), tmp_path
    ).facts


def test_interest_does_not_date_the_autosave_or_steal_its_evidence(
    tmp_path, monkeypatch
):
    url = next(
        p["url"]
        for p in sources.inventory({}, "sber")
        if p["kind"] == "file" and "tax" in sources.placement_topics("sber", p["url"])
    )
    book = original(tmp_path, "document", url, b"agreement")
    monkeypatch.setattr(placement_terms, "SBER", book.digest)
    monkeypatch.setattr(
        editions,
        "document",
        lambda raw: editions.Pages("pdf", {"Стр. 1": DOCUMENT}, {}),
    )
    raw = (
        "<main><h1>Накопления для бизнеса</h1><p>" + SERVICE + "</p></main>"
    ).encode()
    service = original(tmp_path, "html", business_balances.MONEYBOX, raw)

    def tax(page):
        return candidate.infer(
            observation(primary(book, page), bank="sber", product="tax"), tmp_path
        ).facts

    rate, share = tax(service)
    assert rate.anchor == book.digest[:12] + " · Стр. 1"
    assert (rate.start, rate.unit) == (date(2026, 4, 10), "% годовых")
    assert share.anchor == service.digest[:12] + " · На сайте банка"
    assert (share.start, share.number, share.unit) == (None, 1, "% поступления")
    assert not rate.auto and not share.auto
    # Both records were once valid. A historical companion must not be linked
    # solely because it appears in the same test case.
    assert not tax(service.model_copy(update={"observed": DAY - timedelta(days=3)}))
