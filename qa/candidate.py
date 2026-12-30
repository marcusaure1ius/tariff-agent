"""Offline, one-shot inference. Receives only immutable public inputs on stdin."""

import argparse
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from app import documents, feed, placement_data, placement_terms, sources, terms
from app.collect import SIGNAL_TOPICS
from qa import editions
from qa.quality import Change, Fact, Observation, Result, unique


def facts(bank, source):
    start = terms.effective(source.text)
    rows = documents.extract(bank, {source.locator: source.text})
    for row in rows:
        terms.prepare(row, {"start": start})
        if row["amount"] is None:
            continue
        yield (
            row,
            Fact(
                anchor=source.locator,
                number=Decimal(str(row["amount"])),
                unit=row["unit"],
                service=row["service"],
                plan=row["plan"],
                region=row.get("region") or source.region,
                segment=row.get("segment") or source.segment,
                start=row["start"] or None,
                end=row["end"] or None,
                condition=row.get("exception", ""),
                auto=row["approved"],
            ),
        )


def public_terms(obs, source):
    """Read exactly one supplied page with the same parsers used on the server."""
    topics = sources.placement_topics(obs.bank, source.url)
    if obs.product not in topics:
        return
    is_book = source.url.split("?")[0].lower().endswith(".pdf")
    kind = "book" if is_book else "page"
    locator = "Стр. 1" if is_book else "На сайте банка"
    stamp = source.observed.isoformat() + "T12:00:00+03:00"
    item = dict(
        id=source.digest,
        hash=source.digest,
        bank=obs.bank,
        active=True,
        date=stamp,
        url=source.url,
    )
    m = placement_data.Material(
        obs.bank, topics, kind, item, dict(state="ok", at=stamp)
    )
    m.__dict__["blocks"] = {locator: source.text}

    def reading(amount, plan, condition, start=None, end=None, auto=False):
        return Fact(
            anchor=source.locator,
            number=amount,
            unit="% годовых",
            service=obs.product,
            plan=plan,
            region=source.region,
            segment=source.segment,
            start=start,
            end=end,
            condition=condition,
            auto=auto,
        )

    if obs.bank == "wb" and is_book:
        sheet = placement_terms.wb_rate_sheet(m)
        if not sheet:
            return
        start, end, rates, _ = sheet
        if obs.product == "overnight":
            for slot, rate in zip(
                ("до 17:00", "с 17:00 до 19:00"), rates[:2], strict=True
            ):
                yield reading(rate, "Овернайт", slot, start, end, True)
        elif obs.product == "deposit":
            for day, rate in zip((7, 30, 60, 90, 180), rates[2:], strict=True):
                yield reading(
                    rate, "Классический", f"RUB · срок {day} дн.", start, end, True
                )
        return
    if obs.bank == "bspb" and kind == "page" and obs.product == "tax":
        _, grid = placement_terms.bspb_grid(m)
        lower = 0
        for tier in grid.tiers:
            upper = tier.until if tier.until is not None else "∞"
            yield reading(
                tier.rate,
                "Налоговая копилка",
                f"Минимальный остаток · {lower}…{upper} ₽",
            )
            lower = upper
        return
    found, _ = placement_terms.extract([m])
    for o in found:
        if o.product != obs.product or o.example:
            continue
        if o.code == "sber-demand":
            yield reading(
                o.rules.base.tiers[0].rate,
                o.title,
                "Входящий остаток",
                o.start,
                o.end,
                True,
            )
        elif o.product == "deposit":
            for r in o.rules.terms:
                yield reading(
                    r.rate,
                    o.title,
                    f"{o.rules.currency} · срок {r.days} дн.",
                    o.start,
                    o.end,
                )


def placement_result(obs):
    def inspect(src):
        try:
            return list(public_terms(obs, src))
        except (ValueError, KeyError, ArithmeticError):
            return []

    current = inspect(obs.materials[-1])
    if obs.kind == "terms":
        return Result(facts=current)
    previous = inspect(obs.materials[0])

    def key(f):
        return f.plan, f.service, f.unit, f.region, f.segment, f.condition

    changes = []
    for new in current:
        matches = [other for other in previous if key(other) == key(new)]
        if len(matches) == 1 and new.number != matches[0].number:
            changes.append(Change(before=matches[0], after=new, effective=new.start))
    return Result(changes=changes)


def infer(obs, originals=None):
    source = obs.materials[-1]
    if source.format != "excerpt" and obs.kind != "news":
        return editions.replay(obs, originals)
    if obs.kind == "news":
        text = (
            editions.original(originals, source.digest).decode("utf-8")
            if source.format == "publication"
            else source.text
        )
        title, _, summary = text.partition("\n")
        state = {"news": []}
        feed.merge(
            state,
            [
                dict(
                    bank=obs.bank,
                    title=title,
                    url=source.url,
                    summary=summary,
                    date=source.observed.isoformat(),
                )
            ],
        )
        return Result(
            relevant=any(
                n["topic"] in SIGNAL_TOPICS and obs.product in n.get("directions", [])
                for n in state["news"]
            )
        )
    if obs.product != "rko":
        return placement_result(obs)
    current = list(facts(obs.bank, source))
    if obs.kind == "terms":
        return Result(facts=[v for _, v in current])
    previous = list(facts(obs.bank, obs.materials[0]))
    changes = []
    for row, fact in current:
        candidates = [
            (old, v)
            for old, v in previous
            if terms.signature(old) == terms.signature(row)
        ]
        if len(candidates) != 1:
            continue
        old, old_fact = candidates[0]
        if terms.event(old, row):
            changes.append(Change(before=old_fact, after=fact, effective=fact.start))
    return Result(changes=changes)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--originals", type=Path)
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    batch = json.load(sys.stdin, object_pairs_hook=unique)
    results = {}
    for record in batch["inputs"]:
        obs = Observation.model_validate(record)
        if obs.id in results:
            raise ValueError("Повторный идентификатор")
        if args.originals is not None and any(
            r.format == "excerpt" for r in obs.materials
        ):
            raise ValueError("Фрагмент не подтверждает полную приёмку")
        results[obs.id] = infer(obs, args.originals).model_dump(mode="json")
    print(
        json.dumps(
            dict(
                dataset=batch["dataset"],
                nonce=batch["nonce"],
                revision=revision,
                results=results,
            )
        )
    )


if __name__ == "__main__":
    main()
