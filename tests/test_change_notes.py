"""An implication must be traceable to both applicable terms, with no private inputs."""

import pytest

from app import change_notes as notes
from app import regions, resolution


def pair():
    base = dict(
        bank="bspb",
        service="person",
        plan="Деловой.Мобильный",
        approved=True,
        period="операция",
        variant="Внутри банка",
        region="Москва",
        segment="ЮЛ",
        unit="%",
        currency="RUB",
        loc="Пакеты · 31",
        cell="F31",
        sourceType="book",
    )
    old = dict(
        base,
        id="old",
        doc="a" * 32,
        digest="1" * 64,
        observed="2026-12-15",
        start="2026-12-01",
        amount=1.8,
    )
    new = dict(
        base,
        id="new",
        doc="b" * 32,
        digest="2" * 64,
        observed="2026-12-16",
        start="2027-01-01",
        amount=1.9,
    )
    return [
        dict(
            id=r["doc"],
            bank="bspb",
            url=f"https://bspb.ru/{r['id']}.xlsx",
            kind="xlsx",
            date=r["observed"],
            rows=[r],
        )
        for r in (old, new)
    ], resolution.transition(old, new, new["start"])


def test_both_editions_and_impact_including_common_region_group():
    docs, event = pair()
    grouped = regions.group_events(
        [event, dict(event, region="Новосибирск", eventKey="also")]
    )
    [result] = notes.annotate(dict(docs=docs), grouped)
    assert len(result["areas"]) == 2
    detail = result["analysis"]
    assert "0,1 п. п." in detail["impact"] and "100 ₽ выше" in detail["impact"]
    assert detail["action"] and detail["scope"] == "ЮЛ · Внутри банка"
    assert detail["before"]["cell"] == detail["after"]["cell"] == "F31"
    assert detail["before"]["doc"] == docs[0]["id"]
    assert detail["after"]["doc"] == docs[1]["id"]
    assert "analysis" not in event


def test_warning_is_specific_to_new_edition():
    docs, event = pair()
    check = dict(
        date="2026-12-28",
        attempts=[dict(url=docs[1]["url"], state="error", reason="загрузка")],
    )
    [result] = notes.annotate(dict(docs=docs, checks={"bspb": check}), [event])
    detail = result["analysis"]
    assert detail["warning"] and "повторно" in detail["action"]
    check["attempts"][0]["url"] = docs[0]["url"]
    assert not notes.annotate(dict(docs=docs, checks={"bspb": check}), [event])[0][
        "analysis"
    ]["warning"]


@pytest.mark.parametrize(
    "bad", ["upload", "rejected", "missing", "unit", "amount", "bank", "news"]
)
def test_missing_or_inconsistent_basis_excludes_advice(bad):
    docs, event = pair()
    old = docs[0]
    if bad == "upload":
        old["url"] = "upload:Условия"
    elif bad == "news":
        old["channel"] = "press"
    elif bad == "missing":
        docs.pop()
    elif bad == "bank":
        old["bank"] = "tbank"
    elif bad == "rejected":
        old["rows"][0]["status"] = "rejected"
    else:
        old["rows"][0][bad] = 12
    assert "analysis" not in notes.annotate(dict(docs=docs), [event])[0]


def test_only_flat_identical_scopes_get_an_example():
    _, change = pair()
    for overrides in (
        {"beforeVariant": "Другой вариант"},
        {"limit": 800},
        {"tiers": [{"lower": 22000}]},
        {"beforeRules": {"minimum": 400}},
        {"currency": "CNY"},
    ):
        assert "₽" not in notes.implication(dict(change, **overrides))[0]
    text, _ = notes.implication(dict(change, amount=0, before=0, kind="Лимит"))
    assert "лимит" in text and "п. п." not in text
    text, _ = notes.implication(dict(change, amount=0, before=0.3))
    assert "0,3 п. п." in text and "300 ₽ ниже" in text
