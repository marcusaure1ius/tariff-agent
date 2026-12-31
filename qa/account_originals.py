"""Read business savings handbooks from a single immutable assessment input.

A quote can be transcribed even when eligibility and yield remain conditional.
Only numeric cells of the primary edition are predictions. A companion may
establish the effective date of a successor, never add its own table twice.
"""

import hashlib
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from app import account_editions, delo_balance, fingerprints, psb_balance
from app.capture_contract import identity

from .quality import Fact


def materialize(root, material, data):
    """Create the same on-disk original and text index as for a live reading.

    The directory is private to this example. Its read receipt is for the local
    replay only and says nothing about a successful scan of a live bank.
    """
    item = material.item
    expected = "docx" if material.bank == "psb" else "pdf"
    key = hashlib.sha256(data).hexdigest()
    if (
        item.get("kind") != expected
        or item["id"] != item["hash"]
        or item["hash"] != key
        or material.kind != "book"
        or material.url not in account_editions.PAIRS[material.bank]
        or material.item.get("clipped")
        or any(o.get("status") == "read" for o in item.get("ocr", {}).values())
    ):
        raise ValueError("Не подтверждён оригинал сборника")
    receipt = dict(
        id=identity("assessment.v1", material.bank, material.url, key),
        url=material.url,
        observed=item["date"],
        revision=identity("revision.v1", material.bank, material.url, "", "", key),
    )
    item["capture"] = receipt
    (root / "files").mkdir(exist_ok=True)
    path = root / "files" / (key + "." + expected)
    with path.open("xb") as file:
        file.write(data)
    fingerprints.describe(
        item, fingerprints.manifest(root, item, material.blocks, data)
    )
    return dict(
        captureId=receipt["id"],
        date=item["date"],
        files=[receipt],
        attempts=[dict(material.attempt, kind="file", channel="tariffs")],
    )


def quote(proof, number, plan, start, end, *scope):
    return Fact(
        anchor=proof["hash"][:12] + " · " + proof["loc"],
        number=Decimal(number),
        unit="% годовых",
        service="savings",
        plan=plan,
        region="",
        segment="",
        start=start,
        end=end,
        condition=" · ".join(("RUB", *scope)),
        auto=False,
    )


def psb(root, material, check):
    parsed = psb_balance.read(material, material.url, check, root=root)
    if not parsed:
        return
    sheet, proof = parsed
    start = date.fromisoformat(sheet["effective"])
    locations = {p["loc"]: p for p in proof}
    for index, row in enumerate(sheet["rows"], 7):
        cell = locations[psb_balance.TABLE + str(index)]
        for column, number in zip(sheet["cohorts"], row["first"], strict=True):
            # The phrase «проценты не начисляются» is not a quoted number.
            if number is not None:
                yield quote(
                    cell,
                    number,
                    account_editions.PRODUCT["psb"],
                    start,
                    None,
                    row["band"],
                    "первые 60 дней",
                    column,
                )
        if row["later"] is not None:
            yield quote(
                cell,
                row["later"],
                account_editions.PRODUCT["psb"],
                start,
                None,
                row["band"],
                "с 61-го дня",
            )


def delo(root, materials, primary):
    offers, _ = delo_balance.series(materials, root=root)
    for offer in offers:
        table = offer.proof[0]
        # The earlier handbook also appears as a second source on January
        # offers. Only the handbook that actually printed the row is primary.
        if table["hash"] != primary or offer.sources[0].item["hash"] != primary:
            continue
        for tier, label in zip(
            offer.rules.base.tiers, account_editions.BANDS["delo"], strict=True
        ):
            yield quote(
                table,
                tier.rate,
                offer.title,
                offer.start,
                offer.end,
                "договор по 09.03.2026 включительно",
                "остаток на начало дня",
                label,
            )


def facts(bank, ref, originals, prepare):
    if ref.format != "document" or ref.url not in account_editions.PAIRS[bank]:
        return []
    with TemporaryDirectory(prefix="radar-handbook-") as tmp:
        root = Path(tmp)
        materials = []
        for item, data in originals:
            if (
                item.format != "document"
                or item.url not in account_editions.PAIRS[bank]
            ):
                continue
            # Each PSB edition carries its own opening dates and tariff table.
            if bank == "psb" and item.digest != ref.digest:
                continue
            if (
                bank == "delo"
                and ref.url == account_editions.PAIRS["delo"][0]
                and item.digest != ref.digest
            ):
                continue
            m = prepare(bank, item, data)
            if not m or "savings" not in m.topics:
                return []
            check = materialize(root, m, data)
            if bank == "psb":
                return list(psb(root, m, check))
            materials.append(m)
        return list(delo(root, materials, ref.digest)) if bank == "delo" else []
