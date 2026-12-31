"""Published term tables are observations, with no implied contract or ranking."""

import hashlib
import re
from datetime import datetime

from app import deposit_grid, placement_notices, tochka_grid, ubrr_history

from .quality import Fact


def quote(ref, loc, title, number, term, amount, *qualifiers, start=None, end=None):
    return Fact(
        anchor=ref.digest[:12] + " · " + loc,
        number=number,
        unit="% годовых",
        service="deposit",
        plan=title,
        region="",
        segment="",
        condition=" · ".join(("RUB", "срок " + term + " дн.", amount, *qualifiers)),
        start=start,
        end=end,
        auto=False,
    )


def table(ref, notice):
    if ref.url == tochka_grid.URL:
        for row in notice.get("termTable", ()):
            term = tochka_grid.term((row["start"], row["end"]))
            for column, plan in (
                ("standard", "Универсальный"),
                ("flexible", "Универсальный+"),
            ):
                cell = row[column]
                if cell is None:
                    continue
                value = tochka_grid.shown(cell)
                if value is None:
                    raise ValueError("Требуется числовая ставка")
                yield quote(
                    ref,
                    tochka_grid.LOC,
                    plan,
                    value,
                    term,
                    "от 100 тыс. до 1 млрд ₽",
                    "ИП и компании, резиденты РФ",
                )
    elif ref.url == ubrr_history.DETAIL and notice.get("grid"):
        grid = notice["grid"]
        for row in grid["rows"]:
            period = tochka_grid.term((row["start"], row["end"]))
            for amount, value in zip(grid["headers"], row["values"], strict=True):
                yield quote(
                    ref,
                    deposit_grid.SITE,
                    ubrr_history.PLAN,
                    value,
                    period,
                    amount + " ₽",
                    "онлайн без пополнения и изъятия",
                )


def campaign(ref, notice):
    if not notice.get("campaign"):
        return
    # Never borrow the headline percentage or the account-opening deadline.
    # The application's notice has already verified all clauses and the PDF.
    proof = [
        p
        for p in notice["proof"]
        if p["kind"] == "book" and p["hash"] == ref.digest and p["url"] == ref.url
    ]
    [payment] = [p for p in proof if "ставка –" in p["quote"]]
    [participation] = [p for p in proof if "Период проведения Акции" in p["quote"]]
    [rate] = re.findall(r"ставка – (\d+,\d+)% годовых", payment["quote"])
    start, end = [
        datetime.strptime(day, "%d.%m.%Y").date()
        for day in re.findall(r"\d\d\.\d\d\.20\d\d", participation["quote"])
    ]
    yield quote(
        ref,
        payment["loc"],
        "Свои в прибыли",
        deposit_grid.rate(rate),
        "1–30",
        "от 1 млн ₽",
        "по приглашению",
        "без расчётного счёта на 30.11.2026",
        "открытие с 01.12.2026 по 30.12.2026",
        start=start,
        end=end,
    )


def facts(bank, ref, materials, now):
    primary = next(m for m in materials if m.item["id"] == ref.digest)
    if primary.bank != bank or primary.url != ref.url:
        return []
    if bank == "tochka":
        if primary.url != tochka_grid.URL or primary.kind != "page":
            return []
    elif bank == "ubrr":
        if primary.url == deposit_grid.PROMOTION:
            if primary.kind != "book" or primary.item.get("kind") != "pdf":
                return []
        elif primary.url != ubrr_history.DETAIL or primary.kind != "page":
            return []
    else:
        return []
    for m in materials:
        if m.bank != bank:
            return []
        if m.kind == "page" and m.url in (
            tochka_grid.URL,
            ubrr_history.CATALOG,
            ubrr_history.DETAIL,
        ):
            text = m.blocks.get(deposit_grid.SITE, "")
            if not text or m.item["hash"] != hashlib.sha256(text.encode()).hexdigest():
                return []
    notice = placement_notices.notice(bank, "deposit", materials, now)
    if not notice:
        return []
    if not any(
        p["id"] == ref.digest and p["url"] == ref.url for p in notice.get("proof", ())
    ):
        return []
    return list(
        campaign(ref, notice)
        if ref.url == deposit_grid.PROMOTION
        else table(ref, notice)
    )
