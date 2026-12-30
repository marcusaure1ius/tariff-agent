"""Prior bank receipts for the archive. Never return an offer or a live notice."""

from dataclasses import replace

from . import observations, placement_notices, psb_balance, store


def _time(raw):
    try:
        return observations.instant(raw)
    except (TypeError, ValueError, OverflowError):
        return None


def _document(files, url, now):
    books = [
        m
        for m in files
        if m.url == url
        and m.kind == "book"
        and m.item.get("active")
        and m.item.get("url") == url
        and "savings" in m.topics
        and m.bank == "psb"
    ]
    if len(books) != 1:
        return None
    book = books[0]
    last = book.attempt
    failed = _time(last.get("at"))
    if (
        last.get("url") != url
        or last.get("channel") != "tariffs"
        or last.get("state") != "error"
        or last.get("deferredAt")
        or last.get("region")
        or last.get("segment")
        or not failed
        or failed > now
        or book.item.get("sensitive")
        or book.item.get("removed")
    ):
        return None
    return book


def _last_visit(checks, book):
    # A newer failed parse could signal a changed edition. Never look past
    # it for an older file that we happen to recognize.
    latest = []
    for check in checks:
        if check.get("key") != book.bank:
            continue
        for item in check.get("attempts", ()):
            if (
                item.get("url") != book.url
                or item.get("channel") != "tariffs"
                or item.get("region")
                or item.get("segment")
                or item.get("state") in {"deferred", "error"}
            ):
                continue
            when = _time(item.get("at") or check.get("date"))
            if not when:
                return None
            if not latest or when > latest[0][0]:
                latest = []
            if not latest or when == latest[0][0]:
                latest.append((when, check, item))
    if len(latest) != 1:
        return None
    at, check, visit = latest[0]
    received = _time(check.get("date"))
    first = _time(book.first)
    failed = _time(book.attempt["at"])
    if (
        visit.get("state") != "ok"
        or not check.get("captureId")
        or not received
        or not first
        or not at <= received < failed
        or first > received
    ):
        return None
    return check, replace(book, attempt=dict(visit, at=at.isoformat()))


def previous_balance(files, checks, now):
    """Only a failed refresh of the registered document can reveal this archive."""
    inputs = []
    for url in psb_balance.EDITIONS:
        if (book := _document(files, url, now)) and (old := _last_visit(checks, book)):
            inputs.append((book, *old))
    if not inputs:
        return None
    # Keep independent editions together only when proven by one capture.
    check = max((entry[1] for entry in inputs), key=lambda c: _time(c["date"]))
    pair = [(current, old) for current, record, old in inputs if record is check]
    received = _time(check["date"]).astimezone(store.TZ)
    notice = placement_notices.notice(
        "psb", "savings", [old for _, old in pair], received, check=check
    )
    if not notice:
        return None
    proof = notice["proof"]
    matched = {p["url"] for p in proof}
    failure = max(
        (m.attempt for m, _ in pair if m.url in matched),
        key=lambda a: _time(a["at"]),
        default=None,
    )
    if not failure:
        return None
    return dict(
        title=notice["title"],
        checkedAt=received.isoformat(),
        failedAt=failure["at"],
        reason="Банк ограничил доступ к документу (HTTP 403)."
        if (failure.get("reason") or "").startswith("HTTP 403")
        else "Не удалось повторно загрузить документ банка.",
        balanceSheets=notice["balanceSheets"],
        proof=proof,
    )
