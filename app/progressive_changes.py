"""Compare only matching, independently read marginal transfer bands.

The reviewed PDF template fixes the thresholds and the monthly cap. Neither
a change in layout nor an unverified new boundary is a flat percentage.
"""

from decimal import Decimal
from math import isfinite

from . import city_packages, raif_transfers, terms


def format_number(value):
    integer, _, fraction = format(Decimal(str(value)), ",f").partition(".")
    fraction = fraction.rstrip("0")
    return integer.replace(",", " ") + ("," + fraction if fraction else "")


def checked(row, *, projected=False):
    price = row.get("packagePrice")
    proof = row.get("proof")
    tiers = row.get("tiers")
    if (
        row.get("bank") != "raif"
        or row.get("sourceType") != "book"
        or row.get("readerRule") != city_packages.METHOD
        or not row.get("approved")
        or (
            row.get("status") != "approved"
            and not (
                projected
                and row.get("status") in {"scheduled", "effective", "verified"}
            )
        )
        or row.get("service") != "person"
        or row.get("plan") not in city_packages.LABELS
        or row.get("unit") != "%"
        or row.get("amount") is not None
        or row.get("currency") != "RUB"
        or row.get("period") != "операция"
        or not row.get("region")
        or not isinstance(price, dict)
        or price.get("kind") != "progressive"
        or price.get("capRub") != 3000000
        or type(price.get("section")) is not int
        or price["section"] not in raif_transfers.TABLES
        or row.get("clause") != raif_transfers.CLAUSE[price["section"]]
        or not isinstance(proof, dict)
        or not row.get("digest")
        or proof.get("digest") != row["digest"]
        or not isinstance(proof.get("checked"), list)
        or not all(
            k in proof["checked"]
            for k in (
                "pdf_grid",
                "progressive_bands",
                "regional_section",
                "contract_period",
            )
        )
        or not isinstance(tiers, list)
        or len(tiers) != 4
    ):
        return False
    column = city_packages.LABELS.index(row["plan"])
    # Each break is an index in the grid of boundaries, including the leading zero.
    limits = (0, *raif_transfers.LIMITS)
    breaks = raif_transfers.BREAKS[column]
    if column == 0:
        # The first two physical cells are one contiguous free allowance.
        breaks = (breaks[0], *breaks[2:])
    for i, t in enumerate(tiers):
        if (
            not isinstance(t, dict)
            or set(t) != {"lower", "upper", "percent"}
            or type(t["lower"]) is not int
            or (t["upper"] is not None and type(t["upper"]) is not int)
            or t["lower"] != limits[breaks[i]]
            or t["upper"] != limits[breaks[i + 1]]
            or type(t["percent"]) not in (int, float)
            or not 0 <= t["percent"] < 100
            or not isfinite(t["percent"])
            or (i == 0) != (t["percent"] == 0)
        ):
            return False
    return True


def changes(prior, current):
    if (
        not current.get("tiers")
        or not checked(prior)
        or not checked(current)
        or prior["digest"] == current["digest"]
        or terms.signature(prior) != terms.signature(current)
        or prior.get("clause") != current.get("clause")
        or any(
            prior.get(k) != current.get(k)
            for k in (*terms.RULES, "note")
            if k != "tiers"
        )
    ):
        return []
    edits = []
    for a, b in zip(prior["tiers"], current["tiers"], strict=True):
        before, after = a["percent"], b["percent"]
        if before == after:
            continue
        delta = Decimal(str(after)) - Decimal(str(before))
        edits.append(
            dict(
                lower=a["lower"],
                upper=a["upper"],
                before=before,
                after=after,
                deltaPp=format(delta, "f"),
            )
        )
    return edits


def describe(edits):
    parts = []
    for change in edits:
        band = "свыше " + format_number(change["lower"]) + " ₽"
        if change["upper"] is not None:
            band += " до " + format_number(change["upper"]) + " ₽ включительно"
        old, new = map(format_number, (change["before"], change["after"]))
        delta = Decimal(change["deltaPp"])
        sign = "+" if delta > 0 else "−"
        parts.append(
            f"{band} · {old} % → {new} % ({sign}{format_number(abs(delta))} п. п.)"
        )
    return "Месячный объём переводов · " + ". ".join(parts)


def analysis(docs, event):
    """Reproduce a saved difference from the two approved rows before citing it."""

    from . import resolution

    def fact(key, rid):
        doc = docs.get(event.get(key))
        if (
            not doc
            or not event.get(rid)
            or resolution.source_type(doc) != "book"
            or doc.get("bank") != "raif"
            or not doc.get("rows")
        ):
            return {}
        rows = [r for r in doc["rows"] if r.get("id") == event[rid]]
        if len(rows) != 1:
            return {}
        return dict(
            rows[0], bank=doc["bank"], sourceType="book", digest=doc.get("hash")
        )

    before, after = fact("previous", "previousRow"), fact("doc", "id")
    if (
        event.get("bank") != "raif"
        or event.get("sourceType") != "book"
        or not checked(event, projected=True)
        or terms.signature(after) != terms.signature(event)
        or event.get("digest") != after.get("digest")
        or after.get("tiers") != event.get("tiers")
        or before.get("tiers") != (event.get("beforeRules") or {}).get("tiers")
    ):
        return []
    edits = changes(before, after)
    return edits if edits == event.get("bandChanges") else []
