"""Separate missing evidence, duplicate fragments and actual analyst decisions."""

import re
from collections import Counter
from datetime import date, timedelta

from . import fingerprints as fp
from . import reading, resolution, store, terms

PAGE = 10
NUMERIC_PLAN = re.compile(r"\d+(?:\.\d+)+\.?")
GROUPS = ("obsolete", "reference", "error", "duplicate", "research", "expert")


def conflicts(state, day):
    """Show live and announced disagreements once, even across several boundaries."""
    result = {}
    for facts in resolution.groups(state).values():
        if len(facts) < 2:
            continue
        dates = {day}
        for row in facts:
            if resolution.effective(row) > day:
                dates.add(resolution.effective(row))
            if row.get("end") and day <= row["end"] < "9999-12-31":
                dates.add(
                    (date.fromisoformat(row["end"]) + timedelta(days=1)).isoformat()
                )
        for on in sorted(dates):
            _, issue = resolution.decide(facts, on, state.get("rulings"))
            if issue:
                result.setdefault(issue["id"], dict(issue, on=on))
    return sorted(result.values(), key=lambda i: (i["on"], i["bank"], i["id"]))


def settle(question, choice, explanation):
    explanation = explanation.strip()
    if not explanation:
        raise ValueError("Опишите основание решения")
    with store.LOCK:
        s = store.load()
        issue = next(
            (i for i in conflicts(s, store.now()[:10]) if i["id"] == question), None
        )
        if not issue:
            raise LookupError("Условия уже изменились. Обновите список вопросов")
        row = next((r for r in issue["options"] if r["id"] == choice), None)
        if not row:
            raise ValueError("Выберите строку из этого вопроса")
        ruling = dict(row=choice, doc=row["doc"], date=store.now(), reason=explanation)
        s.setdefault("rulings", {})[question] = ruling
        s["audit"].append(dict(action="resolve", question=question, **ruling))
        selected = next(
            x
            for d in s["docs"]
            if d["id"] == row["doc"]
            for x in d["rows"]
            if x["id"] == choice
        )
        changes = resolution.refresh_history(s, issue["bank"], selected)
        resolution.notify(s, changes)
        store.commit(s)
        return ruling


def identity(doc, r):
    """Consolidate only identical evidence with the same scope and applicability."""
    return fp.digest(
        [
            resolution.scope(doc["bank"], r),
            fp.rule(r),
            r.get("start") or doc["date"][:10],
            r.get("end"),
            r.get("cell"),
            r.get("clause"),
            r.get("name"),
            r.get("limitUnit"),
            fp.norm(r.get("quote", "")),
            r.get("needsContext"),
            [
                (x.get("field"), fp.norm(x["quote"]))
                for k in ("context", "footnotes", "supplements")
                for x in r.get(k, [])
            ],
        ]
    )


def gap(row):
    absent = []
    if not row.get("start"):
        absent.append("дата действия")
    if not row.get("region"):
        absent.append("регион")
    if not row.get("segment"):
        absent.append("сегмент")
    if not row.get("plan") or NUMERIC_PLAN.fullmatch(row["plan"].strip()):
        absent.append("пакет")
    if not row.get("service") or row["service"] == "other":
        absent.append("услуга")
    if not (row.get("individual") or row.get("tiers") or row.get("amount") is not None):
        absent.append("ставка")
    if not row.get("unit") or not row.get("currency"):
        absent.append("единица измерения")
    return absent


def classify(s, day, *, filter_row=None):
    """The result is a view, never a mass approval or deletion. Each row is accounted for."""
    known = {
        identity(d, r)
        for d in s["docs"]
        for r in d["rows"]
        if r["approved"] or r.get("status") == "rejected"
    }
    seen = {}
    for doc in s["docs"]:
        for r in doc["rows"]:
            if (
                r["approved"]
                or r.get("status") == "rejected"
                or (filter_row and not filter_row(doc, r))
            ):
                continue
            if (
                not doc.get("active")
                or doc.get("duplicateOf")
                or r.get("status") == "superseded"
            ):
                yield (
                    "obsolete",
                    doc,
                    r,
                    "Редакция заменена или срок действия истёк",
                    "",
                )
                continue
            if not resolution.source_type(doc):
                yield "reference", doc, r, "Справочный материал вне матрицы", ""
                continue
            if r.get("start") and r.get("end") and r["end"] < r["start"]:
                yield "error", doc, r, "Окончание действия раньше начала", ""
                continue
            if r.get("end") and r["end"] < day:
                yield "obsolete", doc, r, "Срок действия истёк", ""
                continue
            plan = (r.get("plan") or "").strip()
            if NUMERIC_PLAN.fullmatch(plan) and re.match(
                re.escape(plan.rstrip(".")) + r"\.?(?:\s|$)",
                r.get("quote", "").lstrip(),
            ):
                yield (
                    "error",
                    doc,
                    r,
                    "Вместо названия пакета извлечён номер пункта",
                    "",
                )
                continue
            if not r.get("quote", "").strip() or not r.get("loc"):
                yield "error", doc, r, "Нужны первоисточник и точная цитата", ""
                continue
            if not terms.verified_numbers(r, reading.evidence_text(r)):
                yield "error", doc, r, "Числа не совпадают с цитатой", ""
                continue
            key = identity(doc, r)
            if key in seen or key in known:
                yield (
                    "duplicate",
                    doc,
                    r,
                    "Совпадают условия, область действия и цитата",
                    key,
                )
                continue
            seen[key] = r["id"]
            if missing := gap(r):
                yield (
                    "research",
                    doc,
                    r,
                    "Нужно найти в источнике " + ", ".join(missing),
                    key,
                )
                continue
            issue = r.get("needsContext") or r.get("checkReason")
            if not issue and (r.get("exception") or r.get("footnotes")):
                issue = "На кого распространяется исключение?"
            if not issue and (r.get("tiers") or r.get("limit") is not None):
                issue = "Какие лимиты и диапазоны действуют для этого пакета?"
            if not issue:
                yield "research", doc, r, "Нужна повторная сверка с источником", key
                continue
            yield "expert", doc, r, issue, key


def question_key(d, r, why, original_id):
    if not (
        d.get("hash")
        and r.get("region")
        and r.get("start")
        and d.get("capture", {}).get("areaEvidence")
    ):
        return original_id
    # Same edition, clause and exact evidence in several explicitly labelled regions.
    unscoped = dict(
        r,
        region="",
        context=[
            item for item in r.get("context", []) if item.get("field") != "region"
        ],
    )
    return fp.digest(
        ["regional-question-v1", d["hash"], r["loc"], why, identity(d, unscoped)]
    )


def summarize(s, day, *, filter_row=None, include_ids=False):
    active = Counter()
    errors = Counter()
    counts = dict.fromkeys(GROUPS, 0)
    by_bank = {}
    questions = {}
    displayed = {}
    ids = {}
    for kind, d, r, why, key in classify(s, day, filter_row=filter_row):
        counts[kind] += 1
        bank = by_bank.setdefault(d["bank"], dict.fromkeys(GROUPS, 0))
        bank[kind] += 1
        if include_ids:
            ids[r["id"]] = kind
        if kind == "expert":
            question = question_key(d, r, why, key)
            displayed[key] = question
            q = questions.setdefault(
                question,
                dict(
                    id=question,
                    kind="exception",
                    bank=d["bank"],
                    doc=d["id"],
                    row=r["id"],
                    reason=why,
                    count=0,
                    members=[],
                ),
            )
            q["count"] += 1
            q["members"].append(
                dict(doc=d["id"], row=r["id"], region=r.get("region", ""))
            )
        elif kind == "duplicate" and key in displayed:
            questions[displayed[key]]["count"] += 1
        elif kind == "error":
            errors[why] += 1
        elif kind == "research":
            active.update(gap(r) or ["сверка с источником"])
    issues = conflicts(s, day) if not filter_row else []
    for d in s["docs"]:
        for r in d["rows"]:
            if (
                r["approved"]
                and d.get("active")
                and (not filter_row or filter_row(d, r))
            ):
                counts["auto" if r.get("auto") else "manual"] = (
                    counts.get("auto" if r.get("auto") else "manual", 0) + 1
                )
    for name in ["manual", "auto"]:
        counts.setdefault(name, 0)
    all_questions = [*issues, *questions.values()]
    audit = Counter(
        x["action"]
        for x in s.get("audit", [])
        if x.get("action") in ("approve", "resolve", "reject", "auto")
    )
    human = audit["approve"] + audit["resolve"] + audit["reject"]
    total = human + audit["auto"]
    result = dict(
        decisions=dict(
            total=total,
            human=human,
            auto=audit["auto"],
            humanPercent=round(human / total * 100, 1) if total else None,
        ),
        counts=counts,
        byBank=by_bank,
        missing=dict(active),
        errors=dict(errors),
        questions=all_questions,
        pageSize=PAGE,
        total=len(all_questions),
        pending=sum(counts[g] for g in GROUPS),
        unique=counts["research"] + counts["expert"],
        conflicts=len(issues),
    )
    if include_ids:
        result["ids"] = ids
    return result
