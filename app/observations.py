"""Source attempts, successful downloads and parsed material are distinct observations."""

from collections import Counter
from datetime import datetime, timedelta
from itertools import chain
from urllib.parse import urldefrag

from . import ocr, store


def instant(value):
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=store.TZ)


def latest(*values):
    return max((v for v in values if v), key=instant, default=None)


def age(value, now, limit=timedelta(days=1)):
    parsed = instant(value)
    return bool(parsed and parsed <= now - limit)


def channel(kind):
    return (
        "news"
        if kind in ("rss", "press")
        else "catalog"
        if kind in ("catalog", "product")
        else "tariffs"
    )


def parse_reason(reason):
    if reason in ocr.PDF_ISSUES:
        return ". ".join(ocr.PDF_ISSUES[reason])
    return {
        "DocumentBundle": "Получен ZIP с вложениями. Нужен отдельный тарифный сборник.",
        "LegacyWord": "Файл DOC старого формата. Нужна копия DOCX или PDF.",
    }.get(
        reason,
        "Файл получен, но извлечь данные не удалось. Проверьте формат документа.",
    )


def sources(result, is_feed):
    """Collapse transports only for the same URL, scope and purpose."""
    records = {}

    def add(
        url,
        kind,
        state,
        reason,
        region="",
        segment="",
        method="",
        time=None,
        stories=None,
    ):
        row = dict(
            url=url,
            kind=kind,
            channel=channel(kind),
            state=state,
            reason=reason,
            region=region,
            segment=segment,
            method=method,
            at=time or result["date"],
        )
        if kind == "press" and state == "ok" and type(stories) is int and stories >= 0:
            row["storyLinks"] = stories
        records[(url, kind, region, segment)] = row
        return row

    for item in result.get("attempts", []):
        add(
            item["url"],
            item["kind"],
            item["state"],
            item.get("reason", ""),
            item.get("region", ""),
            item.get("segment", ""),
            item.get("method", ""),
            item.get("at"),
            item.get("storyLinks"),
        )
    logs = dict(result.get("logs", []))
    if is_feed and logs:
        url = next(iter(logs))
        add(url, "rss", "error" if result.get("failed") else "ok", logs[url])
    known = {r["url"] for r in records.values()}
    for url in result.get("failed", []):
        if url not in known:
            add(
                url,
                "rss" if is_feed else "page",
                "error",
                logs.get(url, "Ошибка получения"),
            )
    timeout_wait = set(result.get("timeoutDeferred", []))
    # A failed or older collector can carry over the queue without ever
    # reaching a link budget. Only a completed new report distinguishes it.
    waiting_reason = (
        "Достигнут лимит ссылок на этот обход. Запрос не отправляли."
        if "timeoutDeferred" in result
        else "Ссылка ожидает следующего обхода. Запрос не отправляли."
    )
    for kind, url, _title in result.get("pending", []):
        if url not in known:
            add(
                url,
                kind,
                "deferred",
                "После трёх тайм-аутов подряд на этом сайте запрос отложили до следующего обхода."
                if url in timeout_wait
                else waiting_reason,
            )
    scoped_failures = set()
    for item in result.get("files", []):
        url = item["url"]
        region, segment = item.get("region", ""), item.get("segment", "")
        previous = records.get((url, "file", region, segment), {})
        failure = item.get("parseFailure")
        message = item.get("bundleNote") or "Документ получен"
        if failure:
            scoped_failures.add((url, failure))
            message = item.get("bundleNote") or parse_reason(failure)
            if failure == "PdfOcrPartial" and item.get("pendingOcr"):
                message = ocr.pending_message(item["pendingOcr"])
        elif previous.get("state") == "parse_error":
            # Multiple editions from one scoped address in the same run.
            # A readable file must not erase a different failed revision.
            continue
        row = add(
            url,
            "file",
            "parse_error" if failure else "ok",
            message,
            region,
            segment,
            previous.get("method", ""),
            time=item.get("observed"),
        )
        if failure in ocr.PDF_ISSUES:
            row["parseCode"] = failure
    # Old receipts stored only [url, type]. New ones distinguish two editions
    # from the same address requested for different regions or segments.
    for url, reason in result.get("processingErrors", []):
        if (url, reason) in scoped_failures:
            continue
        for record in records.values():
            if record["url"] == url or record["url"] == urldefrag(url).url:
                record.update(state="parse_error", reason=parse_reason(reason))
                if reason in ocr.PDF_ISSUES:
                    record["parseCode"] = reason
                else:
                    record.pop("parseCode", None)
    return list(records.values())


def follow_up(previous, current, records):
    """Unique URLs, including failed attempts. Never count a disappearance as a successful visit."""
    old = {u for _, u, _ in previous.get("pending", [])}
    waiting = {u for _, u, _ in current.get("pending", [])}
    requested = {r["url"] for r in records if r["state"] != "deferred"}
    tried = old & requested
    queued = (old - tried) & waiting
    return dict(
        previous=len(old),
        requested=len(tried),
        retained=len(queued),
        removed=len(old - tried - queued),
        added=len(waiting - old),
        waiting=len(waiting),
    )


def update(result, previous, *, is_feed, tables):
    if (
        not is_feed
        and result.get("failed")
        and "pending" not in result
        and previous.get("pending")
    ):
        # The collector failed before producing an inventory. Preserve the
        # last known backlog and regional captions for a subsequent pass.
        result["pending"] = list(previous["pending"])
        result["skipped"] = len(result["pending"])
        result["regionalLinks"] = dict(previous.get("regionalLinks", {}))
    records = sources(result, is_feed)
    if not is_feed:
        result["followUp"] = follow_up(previous, result, records)
    stamp = result["date"]
    result["attempts"] = records
    old = previous.get("freshness", {})
    entries = {}
    for name in ("tariffs", "news", "catalog"):
        group = [r for r in records if r["channel"] == name]
        counts = Counter(r["state"] for r in group)
        prior = old.get(name, {})
        attempted = any(r["state"] != "deferred" for r in group)
        # Old captures have no per-page article counter. Keep their semantics.
        blank = sum(r.get("storyLinks") == 0 for r in group)
        success = latest(
            *(r["at"] for r in group if r["state"] == "ok" and r.get("storyLinks") != 0)
        )
        concrete = counts["ok"] > blank
        received = latest(
            *(
                r["at"]
                for r in group
                if r["kind"] == "file" and r["state"] in ("ok", "parse_error")
            )
        )
        if name == "tariffs" and not is_feed:
            # A page may be readable while its document is unavailable. A
            # successfully downloaded but unparseable file isn't a fresh rate.
            parsed = max(
                0, result["count"] + tables - len(result.get("processingErrors", []))
            )
            concrete = parsed > 0
            success = stamp if concrete else None
            if result["count"] > 0 or tables:
                received = received or stamp
                attempted = True
        elif name == "news" and (
            (result.get("pressCount") and not any("storyLinks" in r for r in group))
            or (is_feed and not result.get("failed"))
        ):
            concrete = True
            success = stamp
            attempted = True
        old_success = prior.get("lastSuccess")
        if name == ("news" if is_feed else "tariffs"):
            old_success = (
                old_success
                or previous.get("lastSuccess")
                or (
                    previous.get("date")
                    if previous.get("count") and not previous.get("processingErrors")
                    else None
                )
            )
        errors = counts["error"] + counts["parse_error"]
        pending = counts["deferred"]
        if not records and not is_feed and name == "tariffs":
            errors += len(result.get("failed", []))
            pending += result.get("skipped", 0)
        state = (
            ("partial" if errors or pending or blank else "checked")
            if concrete
            else "partial"
            if any(r.get("parseCode") == "PdfOcrPartial" for r in group)
            else "failed"
            if errors
            else "empty"
            if attempted
            else "queued"
            if pending
            else "never"
        )
        entries[name] = dict(
            status=state,
            attemptedAt=stamp if attempted else prior.get("attemptedAt"),
            lastReceived=latest(prior.get("lastReceived"), received),
            lastSuccess=latest(old_success, success),
            checked=counts["ok"],
            errors=errors,
            deferred=pending,
            parseErrors=counts["parse_error"],
        )
        if blank:
            entries[name]["withoutArticles"] = blank
    result["freshness"] = entries
    result["lastSuccess"] = entries["news" if is_feed else "tariffs"]["lastSuccess"]
    result["tableCount"] = tables
    result["attempted"] = sum(v["state"] != "deferred" for v in records)
    return entries


def explain(check):
    reasons = Counter(
        row["reason"]
        for row in check.get("attempts", [])
        if row["state"] in ("error", "parse_error")
    )
    if not reasons:
        failed = set(check.get("failed", []))
        reasons.update(msg for url, msg in check.get("logs", []) if url in failed)
    return [dict(reason=reason, count=n) for reason, n in reasons.most_common(4)]


def document_warning(state, doc):
    """Use the exact source first. A successful press release cannot repair a failed PDF."""
    link = urldefrag(doc.get("url", "")).url
    if not link:
        return None
    profile = doc.get("profile")
    if not isinstance(profile, dict):
        profile = {}
    bank = doc["bank"]
    last_check = state.get("checks", {}).get(bank, {})
    # Look back through checks where this file was actually requested. A deferred
    # link or a check of a different URL must not clear the failure.
    for check in chain(
        [last_check] if last_check else [], reversed(state.get("check_history", []))
    ):
        if check.get("key", bank) != bank:
            continue
        if check.get("date", "") < doc.get("date", ""):
            break
        for record in reversed(check.get("attempts", [])):
            if (
                record.get("channel", "tariffs") != "tariffs"
                or urldefrag(record["url"]).url != link
            ):
                continue
            if any(
                record.get(k) and profile.get(k) and record[k] != profile[k]
                for k in ("region", "segment")
            ):
                continue
            if record["state"] == "deferred":
                continue
            if record["state"] in {"error", "parse_error"}:
                return dict(
                    status=record["state"],
                    attemptedAt=record.get("at") or check.get("date"),
                    observed=doc["date"],
                    reason=record.get("reason", ""),
                )
            if record["state"] == "ok":
                return None
    freshness = last_check.get("freshness", {}).get("tariffs", {})
    outages = [
        a
        for a in last_check.get("attempts", [])
        if a.get("channel") == "tariffs" and a["state"] in ("error", "parse_error")
    ]
    area = profile.get("region")
    if outages and all(a.get("region") and a["region"] != area for a in outages):
        return None
    if (
        freshness.get("status") in ("failed", "partial", "empty")
        and (freshness.get("attemptedAt") or "") >= doc["date"]
    ):
        return dict(
            status=freshness["status"],
            attemptedAt=freshness.get("attemptedAt"),
            observed=doc["date"],
            reason="Последняя проверка тарифов банка неполная",
        )
    return None


CAUSES = {
    **ocr.PDF_ISSUES,
    "zip": (
        "Архив с несколькими файлами",
        "Нужна ссылка на конкретный сборник с датой действия.",
    ),
    "legacy": (
        "Документ Word старого формата",
        "Добавьте официальную редакцию в PDF или DOCX.",
    ),
    "parse": (
        "Файл получен, разбор не удался",
        "Откройте документ банка и проверьте его формат.",
    ),
    "access": (
        "Сайт ограничил доступ",
        "Проверьте, есть ли у банка другой публичный адрес. Ограничение не говорит об отсутствии продукта.",
    ),
    "notFound": (
        "Адрес больше не найден",
        "Сверьте адрес с каталогом документов банка.",
    ),
    "timeout": (
        "Истекло время ожидания",
        "При следующем обходе Радар повторит запрос к источнику из реестра.",
    ),
    "certificate": (
        "Не удалось проверить сертификат",
        "Нужна проверка адреса и сертификата сайта.",
    ),
    "limit": ("Сайт ограничил частоту запросов", "Дождитесь следующего обхода."),
    "redirect": (
        "Сайт перенаправляет по кругу",
        "Сверьте конечный адрес публичного документа.",
    ),
    "emptyPage": (
        "На странице нет читаемого текста",
        "Адрес открылся, но прочитать содержимое не удалось. Сверьте страницу в журнале и проверьте, есть ли прямая ссылка на документ банка.",
    ),
    "redirectOrigin": (
        "Сайт перенаправил на другой адрес",
        "Сверьте конечный адрес с реестром официальных источников банка.",
    ),
    "responseFormat": (
        "По ссылке не получен документ",
        "Проверьте, ведёт ли ссылка на тарифный сборник. Банк мог перенести документ в новый раздел.",
    ),
    "downloadLimit": (
        "Загрузка превысила лимит Радара",
        "Проверьте размер документа и журнал сборщика. Сайт мог быть доступен.",
    ),
    "network": (
        "Нет соединения с сайтом",
        "Проверьте доступность адреса из сети сборщика.",
    ),
    "server": (
        "Сайт вернул ошибку сервера",
        "Сверьте результат следующего обхода с журналом этого адреса.",
    ),
    "transport": (
        "Ошибка при запросе к источнику",
        "Подробности запроса есть в журнале источника.",
    ),
}


def failure_cause(record):
    reason = record.get("reason", "").lower()
    if record["state"] == "parse_error":
        if record.get("parseCode") in ocr.PDF_ISSUES:
            return record["parseCode"]
        if "zip" in reason or "documentbundle" in reason:
            return "zip"
        if (
            "doc старого" in reason
            or "legacyword" in reason
            or "xlrderror" in reason
            and record["url"].lower().endswith(".doc")
        ):
            return "legacy"
        return "parse"
    if record["state"] != "error":
        return None
    if "http 429" in reason:
        return "limit"
    if "http 404" in reason or "http 410" in reason:
        return "notFound"
    if any(
        k in reason
        for k in [
            "http 401",
            "http 403",
            "ограничил доступ",
            "проверка браузера на сайте",
        ]
    ):
        return "access"
    if "на странице нет доступного текста" in reason:
        return "emptyPage"
    if "сертификат" in reason or "err_cert" in reason:
        return "certificate"
    if "тайм-аут" in reason or "ожидания" in reason or "timeout" in reason:
        return "timeout"
    if "много перенаправлений" in reason:
        return "redirect"
    if "переадресация за пределы" in reason:
        return "redirectOrigin"
    if "превышен лимит" in reason:
        return "downloadLimit"
    if any(k in reason for k in ("нет документа", "ответ другого формата")):
        return "responseFormat"
    if any(
        k in reason
        for k in (
            "сетевой адрес сайта",
            "установить соединение",
            "соединение прервано",
            "err_name_not_resolved",
        )
    ):
        return "network"
    if any(k in reason for k in ("http 500", "http 502", "http 503", "http 504")):
        return "server"
    return "transport"


def causes(check, channel):
    counts = Counter(
        code
        for r in check.get("attempts", [])
        if r.get("channel") == channel and (code := failure_cause(r))
    )
    return [
        dict(code=code, label=CAUSES[code][0], hint=CAUSES[code][1], count=n)
        for code, n in counts.most_common()
    ]


class PriceSources:
    """Resolve each document once per request and keep unavailable quotes out of ranks."""

    def __init__(self, state):
        self.state = state
        self.docs = {d["id"]: d for d in state["docs"] if d.get("id")}
        self.checked = {}
        self.gaps = {}

    def current(self, row):
        valid = True
        backed = False
        for ref in (*row.get("evidence", ()), *row.get("support", ())):
            uid = ref.get("doc")
            if uid is None and row.get("estimate") and row["bank"] == "sber":
                # The ATM estimate cites a notice separately from the two
                # required books. It cannot stand in for either document.
                from .portrait_tariffs import SBER_NOTICE

                if ref.get("url") == SBER_NOTICE:
                    continue
            doc = self.docs.get(uid)
            if not doc or doc["bank"] != row["bank"]:
                return False
            backed = True
            if uid not in self.checked:
                self.checked[uid] = document_warning(self.state, doc)
            warning = self.checked[uid]
            if not warning:
                continue
            valid = False
            # No raw error text or source URL is required to explain the exclusion.
            entry = self.gaps.setdefault(
                uid,
                dict(
                    bank=doc["bank"],
                    doc=uid,
                    status=warning["status"],
                    attemptedAt=warning.get("attemptedAt"),
                    observed=doc.get("date"),
                    plans=[],
                ),
            )
            if row["plan"] not in entry["plans"]:
                entry["plans"].append(row["plan"])
        return valid and backed

    def summary(self):
        return sorted(self.gaps.values(), key=lambda d: (d["bank"], d["doc"]))
