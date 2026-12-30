"""Bind Tochka's bank fee and the separate AO licence. No new-client or regional claim."""

import hashlib
import re
from typing import NamedTuple

from . import fingerprints, reference_fees, scenarios, store, terms
from .capture_contract import identity
from .catalog import category
from .documents import MAX_BYTES

ROOT = "https://tochka.com/links/tariffs/"
INDEX = "https://tochka.com/tariffs/"
CHANGE = "2027-01-01"


class Edition(NamedTuple):
    path: str
    start: str
    digest: str
    text: str


# Only the indicated tables and conditions were checked in the January documents.
# Do not use these hashes to enable the other services in the portrait calculator.
STANDARD = (
    Edition(
        "ao",
        "2026-12-01",
        scenarios.EDITIONS["license"],
        "bbc5b4466568b0ffa7647abde8fccc479286b916739730907943402164c0d580",
    ),
    Edition(
        "bank-tochka",
        "2026-12-01",
        scenarios.EDITIONS["tochka"],
        "5c395a1db13bcee04a8db49378a6957200c3d9a684ceaae4beb52b2ee86d6365",
    ),
    Edition(
        "bank-tochka",
        CHANGE,
        "8478a537d875076675306c6c16af2d8e702d3044d2c3754a369599c629076047",
        "b2c709d62a2bd26d95e5707034fa771aaa08f31a0d18c791d8298768c33e13c7",
    ),
)
ALL = (
    Edition(
        "ao-mozhno-vse",
        "2026-11-16",
        scenarios.EDITIONS["all_license"],
        "bdd203ca767b573e27e79529e6c724a5f3614379e5862ccf0145f5f40e9ede19",
    ),
    Edition(
        "bank-mozhno-vse",
        "2026-12-01",
        scenarios.EDITIONS["all_bank"],
        "08649f59b18ae9d01c4c4fd651874e17dc750fd10098f23889c2af9e4d030b33",
    ),
    Edition(
        "bank-mozhno-vse",
        CHANGE,
        "cbd2809975ca7bcc6a42f823d08a1a62439d6a9d16db40d2d743a9f6fd235a91",
        "416a512999e6084616cf519a37c88fbb75f9173b76d244638b2b42f9319474a3",
    ),
)


def read(state, check, day, edition):
    """A dated link alone is insufficient. The current link must fetch the same bytes."""
    base = ROOT + edition.path + "/"
    active = base + "active/"
    dated = base + "update-" + edition.start.replace("-", "") + "/"
    found = [
        d
        for d in state["docs"]
        if d.get("bank") == "tochka"
        and d.get("active")
        and any(
            item.get("url") == active and not item.get("detached")
            for item in (d, *d.get("origins", ()))
        )
    ]
    if len(found) != 1:
        return None
    doc = found[0]
    if (
        doc.get("url") not in (dated, active)
        or doc.get("hash") != edition.digest
        or doc.get("start") != edition.start
        or day < edition.start
        or (doc.get("end") or "9999") < day
        or not doc.get("date")
        or doc["date"][:10] > day
        or doc.get("kind") != "pdf"
        or doc.get("duplicateOf")
        or doc.get("referenceOnly")
        or any(doc.get(k) for k in ("plan", "segment", "region", "detached"))
        or any((doc.get("profile") or {}).values())
        or any(row.get("status") == "rejected" for row in doc.get("rows", ()))
        or (doc.get("capture") or {}).get("revision")
        != identity("revision.v1", "tochka", doc["url"], "", "", edition.digest)
        or not reference_fees.current_receipt(doc, check, active, parent=INDEX)
        or not reference_fees.current_receipt(doc, check, dated, parent=INDEX)
    ):
        return None
    path = store.ROOT / "files" / (edition.digest + ".pdf")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        return None
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != edition.digest:
            return None
    pages = store.pages(doc)
    if fingerprints.digest(pages) != edition.text:
        return None
    return dict(
        doc=doc["id"],
        source=dated,
        loc="Стр. 2",
        digest=edition.digest,
        publishedStart=edition.start,
    ), pages


def section(page, heading):
    paragraphs = [line for line in page.splitlines() if line.startswith(heading)]
    if len(paragraphs) != 1:
        raise ValueError("Сноска не определена однозначно")
    return page[page.index(paragraphs[0]) :].splitlines()


def pairs(licence, bank, single):
    lref, lp = licence
    bref, bp = bank
    prices = lp["Стр. 2"].splitlines()
    transfers = bp["Стр. 2"].splitlines()
    scope_page, rule_page = ("Стр. 6", "Стр. 7") if single else ("Стр. 7", "Стр. 9")
    scope = section(bp[scope_page], "1. На Тарифном пакете")
    rule = section(
        bp[rule_page],
        "10. Включая" if single else "16. Включая",
    )
    for name, line, payment in (
        [("Можно всё", 10, 13)]
        if single
        else [("Начало", 16, 20), ("Развитие", 13, 17)]
    ):
        if name not in prices[4] or name not in transfers[4]:
            raise ValueError("Пропущен заголовок тарифного пакета")
        fee = re.match(r"([1-9]\d{0,2}(?: \d{3})*) рублей", prices[line])
        entry = " ".join(transfers[payment : payment + (1 if single else 3)])
        limit = re.fullmatch(
            r"(\d+) (?:шт\. бесплатно,|штук – входит в Тарифный пакет,) свыше - (\d+) рублей за каждый платеж",
            entry,
        )
        if not fee or not limit:
            raise ValueError("Не удалось прочитать цену и лимит")
        licence_fee = dict(
            **lref,
            service="monthly",
            unit="₽/мес.",
            amount=int(fee[1].replace(" ", "")),
            quote="\n".join(prices[4 : line + (1 if single else 3)]),
            rule="Стр. 2",
            exclusions=dict(
                loc="Стр. 2",
                quote="\n".join(prices[10:18] if single else prices[31:39]),
            ),
            note="АО «Точка» берёт плату за базовую лицензию при первой операции в расчётном периоде. Если операций не было или клиент платил только банку и оператору, лицензия бесплатна.",
        )
        charge = dict(
            **bref,
            service="payment",
            unit="₽/платёж",
            amount=int(limit[2]),
            limit=int(limit[1]),
            quote="\n".join(transfers[4 : payment + (1 if single else 3)]),
            rule=rule_page,
            exclusions=dict(loc=rule_page, quote="\n".join(rule[:3])),
            allowance=dict(loc=scope_page, quote="\n".join(scope[:4])),
            note="Банк Точка считает лимит по всем счетам клиента за календарный месяц. В него входят платежи ИП и юрлицам в другие банки, в том числе через СБП B2B.",
        )
        for item, companion in ((licence_fee, charge), (charge, licence_fee)):
            yield dict(
                **item,
                plan=name,
                kind="paired",
                comparable=False,
                region="",
                segment="ИП и ЮЛ",
                companion={
                    k: v
                    for k, v in companion.items()
                    if k
                    in (
                        "service",
                        "amount",
                        "limit",
                        "unit",
                        "publishedStart",
                        "doc",
                        "digest",
                        "loc",
                        "source",
                        "quote",
                    )
                },
            )


def add_offers(out, state, day, q):
    check = state.get("checks", {}).get("tochka", {})
    if (
        day != store.now()[:10]
        or check.get("date", "")[:10] != day
        or not check.get("captureId")
        or q.segment not in ("", "ИП", "ЮЛ")
        or q.service not in ("", "monthly", "payment")
    ):
        return
    for editions, single in ((STANDARD, False), (ALL, True)):
        try:
            bank = read(state, check, day, editions[2 if day >= CHANGE else 1])
            if not bank:
                continue
            licence = read(state, check, day, editions[0])
            if not licence:
                continue
            rows = list(pairs(licence, bank, single))
        except (KeyError, IndexError, ValueError, OSError, TypeError):
            continue
        for item in rows:
            service = item["service"]
            if (not q.service or q.service == service) and (
                not q.category or q.category == category(terms.SERVICES[service][0])
            ):
                out.setdefault("tochka", {}).setdefault(service, []).append(
                    dict(**item, observed=check["date"])
                )
