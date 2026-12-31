"""Immutable observations of built-in portfolios. A gap never copies a previous day."""

from collections import defaultdict
from datetime import date

from . import (
    fingerprints,
    observations,
    ozon_terms,
    profiles,
    regions,
    scenarios,
    sources,
    territories,
    vtb_portfolio,
)

RAIF = territories.RAIF
CALENDAR = "rko_days"
OFFERS = "rko_offers"
BUILTINS = {p["id"]: p["profile"] for p in profiles.presets()}


def iso(value):
    try:
        return date.fromisoformat((value or "")[:10]).isoformat()
    except (ValueError, TypeError):
        return ""


def reference(doc):
    raif = doc.get("hash") == scenarios.EDITIONS["raif"] and doc["bank"] == "raif"
    profile = doc.get("profile")
    chosen = profile.get("region") if isinstance(profile, dict) else None
    area = regions.canonical(doc.get("region") or chosen)
    if chosen and doc.get("region") and regions.canonical(chosen) != area:
        area = regions.canonical(chosen) if area == regions.NATIONAL else ""
    areas = RAIF if raif else [area] if area else []
    reissue = doc["bank"] == "ozon" and doc["hash"] == ozon_terms.DOCUMENT[0]
    return dict(
        id=doc["id"],
        source=doc.get("url", ""),
        hash=doc["hash"],
        title=doc["title"][:240],
        areas=areas,
        scopeNote="Раздел I.1, стр. 5. Договоры с 6 апреля 2022 года, для указанных в разделе городов."
        if raif
        else "",
        issue=ozon_terms.PUBLISHED.isoformat()
        if reissue
        else (
            "2026-12-11" if doc["hash"] == scenarios.EDITIONS["SP377"] else "2026-11-13"
        )
        if doc["hash"] in {scenarios.EDITIONS[k] for k in scenarios.ALFA}
        else "",
        received=doc["date"],
        start=iso(doc.get("start")) or ("2026-11-01" if raif else ""),
        end=iso(doc.get("end")),
        locs=["Стр. 1"] if raif or reissue or doc["bank"] == "alfa" else [],
    )


def local_terms(state, day):
    # Do not silently extend a base package to a city with a separate local edition.
    exceptions = set()
    for doc in state.get("docs", []):
        if not doc.get("active") or doc.get("referenceOnly") or doc.get("duplicateOf"):
            continue
        for row in doc.get("rows", []):
            if row.get("status") in ("superseded", "rejected") or not row.get("plan"):
                continue
            area = regions.canonical(row.get("region"))
            if not area or area == regions.NATIONAL:
                continue
            if (
                (row.get("start") or doc.get("start") or "")
                <= day
                <= (row.get("end") or doc.get("end") or "9999")
            ):
                exceptions.add(
                    (
                        doc["bank"],
                        area,
                        row.get("segment") or "Все",
                        row["plan"].split(" · ")[0],
                        doc["id"],
                    )
                )
    return [list(x) for x in sorted(exceptions)]


class Capture:
    def __init__(self, state, stamp):
        self.day = stamp[:10]
        self.stamp = stamp
        self.state = state
        self.schedule = vtb_portfolio.Schedule(state, self.day)
        self.docs = {
            d["id"]: d
            for d in state["docs"]
            if d.get("active")
            and d.get("hash")
            and not d.get("duplicateOf")
            and not d.get("referenceOnly")
        }
        self.proofs = {}
        self.prices = {}
        self.inputs = {}
        self.warnings = {}
        self.rows = defaultdict(list)

    def collect(self, preset, row):
        profile = preset["id"]
        if profile not in BUILTINS or preset["profile"] != BUILTINS[profile]:
            return
        references = {}
        for e in row["evidence"]:
            doc_id = e.get("doc")
            if not doc_id:
                continue
            doc = self.docs.get(doc_id)
            if (
                not doc
                or doc["bank"] != row["bank"]
                or (doc.get("date") or "")[:10] > self.day
            ):
                return
            if doc_id not in self.proofs:
                self.proofs[doc_id] = reference(doc)
                if warning := observations.document_warning(self.state, doc):
                    self.warnings[doc_id] = dict(
                        observed=doc["date"], attempted=warning.get("attemptedAt")
                    )
            if doc_id not in references:
                proof = self.proofs[doc_id]
                references[doc_id] = dict(proof, locs=proof["locs"].copy())
            if rule := row.get("registration"):
                references[doc_id].update(
                    areas=vtb_portfolio.registration_scope(rule),
                    start=rule["start"],
                    scopeNote=rule["zone"]
                    + ". Расчёт по адресу регистрации и обслуживания.",
                )
            refs = references[doc_id]["locs"]
            if e["loc"] not in refs:
                refs.append(e["loc"])
        if not references:
            return
        self.inputs[profile] = preset["profile"].copy()
        item = dict(
            bank=row["bank"],
            segment=preset["profile"]["segment"],
            plan=row["plan"],
            addon=row["addon"],
            terms=row.get("terms", {}).copy(),
            costs={k: str(v) for k, v in row["costs"].items()},
            total=str(row["total"]),
            access=row["access"],
            limits=row["limits"].copy(),
            estimate=row.get("estimate", False),
            **({"missingFee": row["missingFee"]} if row.get("missingFee") else {}),
            evidence=list(references.values()),
            note=row["note"],
        )
        if rule := row.get("registration"):
            item["registration"] = rule.copy()
        key = fingerprints.digest(item)
        self.prices[key] = item
        self.rows[profile].append(key)

    def finish(self):
        days = self.state.setdefault(CALENDAR, {})
        if days.get(self.day, {}).get("observed", "") > self.stamp:
            return
        gaps = {}
        if published := self.schedule.publication:
            doc, start, packages = published
            for key, profile in BUILTINS.items():
                if profile["person"] > 150000:
                    gaps[key] = {"vtb": vtb_portfolio.ABOVE}
                    self.inputs[key] = profile.copy()
                    continue
                for package in packages:
                    row = vtb_portfolio.quote(profile, doc, start, package)
                    if row:
                        self.collect(dict(id=key, profile=profile), row)
        archive = self.state.setdefault(OFFERS, {})
        archive.update(self.prices)
        old = days.get(self.day)
        days[self.day] = dict(
            observed=self.stamp,
            inputs=self.inputs,
            refs=dict(self.rows),
            warnings=self.warnings,
            local=local_terms(self.state, self.day),
        )
        if gaps:
            days[self.day]["issues"] = gaps
        if old:
            candidates = {key for row in old["refs"].values() for key in row}
            for day in days.values():
                for codes in day["refs"].values():
                    candidates.difference_update(codes)
                if not candidates:
                    break
            for key in candidates:
                archive.pop(key, None)


def record(state, stamp):
    """A live comparison may take a local snapshot. Only a completed checkpoint persists it."""
    capture = Capture(state, stamp)
    for preset in profiles.presets():
        p = profiles.Profile(**preset["profile"])
        for row in profiles.observed(
            state, p, as_of=stamp[:10], schedule=capture.schedule
        ):
            if not row.get("registration"):
                capture.collect(preset, row)
    capture.finish()


def scope(row, record, region, day):
    docs = row.get("evidence", [])
    if not docs:
        return "Нет основания в тарифном сборнике"
    for doc in docs:
        if doc["id"] in record.get("warnings", {}):
            return "Не удалось обновить источник. Сохранённую стоимость показываем отдельно"
        if not doc["areas"] and not doc["start"]:
            return "Регион и дата вступления в силу не подтверждены"
        if not doc["areas"]:
            return "В сборнике не подтверждён регион"
        if region not in doc["areas"] and regions.NATIONAL not in doc["areas"]:
            if row.get("registration"):
                return "Другая зона регистрации. Нужен подтверждённый адрес регистрации в регионе сравнения"
            return "Сборник относится к другому региону"
        if not doc["start"]:
            return "Дата вступления в силу не подтверждена"
        if not doc["start"] <= day <= (doc.get("end") or "9999"):
            return "За пределами срока действия редакции"
    ids = {doc["id"] for doc in docs}
    for bank, area, segment, plan, doc_id in record["local"]:
        if (
            bank == row["bank"]
            and (region == area or region == regions.NATIONAL)
            and segment in ("Все", row["segment"])
            and row["plan"] == plan
            and (doc_id not in ids or any(regions.NATIONAL in d["areas"] for d in docs))
        ):
            return "Есть отдельное местное условие. Полная стоимость требует сверки"
    return ""


def missing_bank(bank):
    return (
        "Нет полной проверенной стоимости для этого портрета"
        if bank in sources.BANKS
        else "Банк не входит в реестр"
    )
