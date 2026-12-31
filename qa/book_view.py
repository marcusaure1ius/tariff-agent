"""Local, read-only review of an archive. No content or executable code from a bank."""

from datetime import date, datetime
from html import escape
from pathlib import Path

from qa import vtb_catalog
from qa.book_pool import HOME, SERIES, URL

FLAGS = {
    "unresolved": "Не удалось получить документ",
    "repeatLink": "Повтор строки",
    "open": "Банк не указал дату окончания",
    "container": "Проверьте структуру файла",
    "tuning": "Исключено после настройки",
    "duplicate": "Повтор файла",
    "overlap": "Пересекаются даты",
    "bundle": "Сверить состав архива",
    "pending": "Ожидает разметки",
}
REASONS = {
    "caption": "описание не распознано",
    "address": "адрес не соответствует периоду",
    "unconfirmed": "нет подтверждения адреса файла",
    "denied": "банк отказал в доступе",
    "deferred": "сбор остановлен после отказа",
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
    if not row.get("end"):
        return "С " + day(row["start"])
    if row["start"] == row["end"]:
        return day(row["start"])
    return day(row["start"]) + " — " + day(row["end"])


def record(row, entries, previous, *, sheets=False):
    i = int(row["position"])
    flag = row["review"]
    status = FLAGS[flag]
    if flag == "repeatLink":
        status += f" № {row['duplicateOf']}"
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
    trusted = URL.fullmatch(link)
    if sheets:
        trusted = link.startswith(vtb_catalog.BASE) and vtb_catalog.LINK.fullmatch(
            link.removeprefix(vtb_catalog.BASE)
        )
    if trusted:
        kind = f'<a href="{escape(link)}" rel="noreferrer noopener" target="_blank" aria-label="Открыть на сайте банка, запись {i}">{kind} ↗</a>'
    mark = row.get("digest")
    fingerprint = (
        f"<details><summary>{escape(mark[:12])}…</summary><code>{escape(mark)}</code></details>"
        if mark
        else "—"
    )
    earlier = int(previous.get(mark, 0)) if flag == "pending" else None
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
    sheets = report["series"] == "vtb.smb.xlsx"
    if not sheets and report["series"] != SERIES:
        raise ValueError("Неизвестный каталог")
    comparison = (
        "В пару входят разные таблицы с соседними периодами и известными датами окончания. "
        "Повтор ссылки в каталоге учитывается один раз. "
        f"Без общих файлов можно выбрать до {int(stats['disjointPairs'])} пар."
        if sheets
        else "В пару входят разные PDF с соседними периодами. "
        "Повторы, пересечения дат и архивы требуют отдельной сверки."
    )
    note = (
        "Для этих дат в проверенной серии нет редакций. Сравнение через разрыв могло бы пропустить промежуточное изменение."
        if report["gaps"]
        else "Сверены даты из названий документов. Изменения внутри файлов ещё предстоит проверить."
    )
    gaps = "".join(f"<li>{period(g)}</li>" for g in report["gaps"])
    if not gaps:
        gaps = "<li>Между известными периодами разрывов нет</li>"
    positions = {
        record["digest"]: record["position"]
        for record in rows
        if record["review"] == "pending"
    }
    previous = {
        obs["materials"][1]["digest"]: positions[obs["materials"][0]["digest"]]
        for obs in report["observations"]
        if obs["kind"] == "pair"
    }
    rendered = "".join(record(r, rows, previous, sheets=sheets) for r in rows)
    template = Path(__file__).with_name("book_view.html").read_text()
    return (
        template.replace(
            "{{date}}", datetime.fromisoformat(report["started"]).strftime("%d.%m.%Y")
        )
        .replace("{{index}}", vtb_catalog.INDEX if sheets else HOME)
        .replace("{{bank}}", "ВТБ" if sheets else "УБРиР")
        .replace(
            "{{title}}",
            "Тарифы ВТБ для малого и среднего бизнеса"
            if sheets
            else "Рублёвые тарифы УБРиР",
        )
        .replace("{{gapNote}}", note)
        .replace("{{comparison}}", comparison)
        .replace("{{gaps}}", gaps)
        .replace("{{rows}}", rendered)
        .replace("{{sha}}", escape(report["capture"]))
        .replace(
            "{{numbers}}",
            "".join(
                f"<div><dt>{name}</dt><dd>{escape(str(value))}</dd></div>"
                for name, value in (
                    ("Получено по ссылкам", f"{stats['saved']} из {stats['requests']}"),
                    ("Разных файлов", stats["unique"]),
                    (
                        "XLSX для разметки" if sheets else "PDF для разметки",
                        stats["terms"],
                    ),
                    ("Пар для сверки", stats["pairs"]),
                )
            ),
        )
    )
