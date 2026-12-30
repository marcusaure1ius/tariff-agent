"""Local, read-only review of an archive. No content or executable code from a bank."""

from datetime import date, datetime
from html import escape
from pathlib import Path

from qa.book_pool import HOME, URL

FLAGS = {
    "unresolved": "Не удалось получить документ",
    "tuning": "Исключено после настройки",
    "duplicate": "Повтор файла",
    "overlap": "Пересекаются даты",
    "bundle": "Сверить состав архива",
    "pending": "Ожидает разметки",
}
REASONS = {
    "caption": "описание не распознано",
    "dates": "проверить даты",
    "link": "проверить ссылку",
    "redirect": "сменился адрес",
    "budget": "лимит загрузки",
    "format": "тип файла не совпал",
    "unavailable": "нет ответа",
}


def day(iso):
    return date.fromisoformat(iso).strftime("%d.%m.%Y")


def period(row):
    if not row.get("start"):
        return "Нет периода"
    return day(row["start"]) + " — " + day(row["end"])


def record(row, entries, previous):
    i = row["position"]
    flag = row["review"]
    status = FLAGS[flag]
    if flag == "duplicate":
        others = [
            f"№ {x['position']}"
            for x in entries
            if x.get("digest") == row["digest"] and x["position"] != i
        ]
        status = (
            "Тот же файл, что в " + ", ".join(others) if others else "Дубль вложения"
        )
    if flag == "unresolved":
        key = row.get("skip") or row.get("status", "")
        status += " · " + REASONS.get(key, key)
    kind = escape(row.get("kind", "—").upper())
    if row.get("members"):
        kind += f" · {len(row['members'])} PDF"
    link = row.get("url", "")
    if URL.fullmatch(link):
        kind = f'<a href="{escape(link)}" rel="noreferrer noopener" target="_blank" aria-label="Открыть на сайте банка, запись {i}">{kind} ↗</a>'
    mark = row.get("digest")
    fingerprint = (
        f"<details><summary>{escape(mark[:12])}…</summary><code>{escape(mark)}</code></details>"
        if mark
        else "—"
    )
    earlier = previous.get(mark)
    pair = (
        f'<a class="pair" href="#file-{earlier}">Сверить с № {earlier:02}</a>'
        if earlier
        else ""
    )
    return f"""<tr class="{flag}" id="file-{i}"><td data-k="№">{i:02}</td>
<td data-k="Период">{period(row)}</td>
<td data-k="У банка">{kind}</td>
<td data-k="Статус"><span>{escape(status)}</span>{pair}</td>
<td data-k="SHA-256">{fingerprint}</td></tr>"""


def render(report):
    if report["eligible"] is not False or report["split"] != "intake":
        raise ValueError("Только предварительный сбор")
    stats = report["stats"]
    rows = report["entries"]
    gaps = "".join(f"<li>{period(g)}</li>" for g in report["gaps"])
    if not gaps:
        gaps = "<li>Между известными периодами разрывов нет</li>"
    positions = {
        record["digest"]: record["position"] for record in rows if "digest" in record
    }
    previous = {
        obs["materials"][1]["digest"]: positions[obs["materials"][0]["digest"]]
        for obs in report["observations"]
        if obs["kind"] == "pair"
    }
    rendered = "".join(record(r, rows, previous) for r in rows)
    template = Path(__file__).with_name("book_view.html").read_text()
    return (
        template.replace(
            "{{date}}", datetime.fromisoformat(report["started"]).strftime("%d.%m.%Y")
        )
        .replace("{{index}}", HOME)
        .replace("{{gaps}}", gaps)
        .replace("{{rows}}", rendered)
        .replace("{{sha}}", escape(report["capture"]))
        .replace(
            "{{numbers}}",
            "".join(
                f"<div><dt>{name}</dt><dd>{value}</dd></div>"
                for name, value in (
                    ("Получено по ссылкам", f"{stats['saved']} из {stats['requests']}"),
                    ("Разных файлов", stats["unique"]),
                    ("PDF для разметки", stats["terms"]),
                    ("Пар для сверки", stats["pairs"]),
                )
            ),
        )
    )
