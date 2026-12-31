"""Inventory issued offline forms without publishing evidence or scoring answers."""

import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from html import escape
from pathlib import Path

from qa import review_capacity, review_check

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent / "data"
MARK = "<!-- radar-local-review-index-v1 -->"
# Keep the alternative language-model pass and the tuning exercises out.
FORMS = {
    "first": (
        "qa-press",
        "",
        "labels/news_review.html",
        "articles",
        "Market Watch · первая выборка",
        "Отметьте все продукты, к которым относится публикация. Сверьте заголовок и текст.",
    ),
    "topics": (
        "qa-press",
        "",
        "labels/news_review.html",
        "articles",
        "Market Watch · тематическая выборка",
        "Проверьте темы публикаций, включая косвенные упоминания продукта.",
    ),
    "ubrr": (
        "qa-terms",
        "passages-v1",
        "labels/news_review.html",
        "passages",
        "УБРиР · сборники РКО",
        "Проверьте роль даты и условия платы за счёт в контексте страницы.",
    ),
    "vtb": (
        "qa-terms",
        "sheet-fees-v2",
        "labels/news_review.html",
        "passages",
        "ВТБ · плата за обслуживание",
        "Сопоставьте строки и столбцы пакета. Различайте нулевую плату и пустое поле.",
    ),
    "bspb": (
        "qa-terms",
        "single-cells-v2-stream",
        "labels/news_review.html",
        "passages",
        "Банк «Санкт-Петербург» · услуги и комиссии",
        "Определите вид услуги или способ расчёта комиссии по одной ячейке. Эта разметка не подтверждает точную цену или дату.",
    ),
    "rates": (
        "qa-terms",
        "wb-rates-v1",
        "wb_review.html",
        "cards",
        "ВБ Банк · ставки",
        "Проверьте полные страницы со ставками и периодами. Можно отметить неразборчивую таблицу.",
    ),
    "terms": (
        "qa-terms",
        "wb-conditions-v1",
        "condition_review.html",
        "documents",
        "ВБ Банк · условия договоров",
        "Проверьте договоры, отдельные положения и пары редакций. Укажите основание каждого решения.",
    ),
}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Повторяющееся поле")
    return obj


# Exact template bytes from earlier published forms. A later UI change must
# not force rewriting a blinded batch or invalidate an existing draft.
LEGACY = {
    "articles": (
        10918,
        7355,
        "0ade24bb4e71fe6e730685679a59baa288dd6ac98d2ca77dd23cc1fbb84ab9cc",
    ),
    "passages": (
        14749,
        11501,
        "79ae96bb44996caece8654d5eda9ef40d3055361cfe97be60f81f3087eaafbce",
    ),
}


def packet(path, template, group):
    prefix, suffix = template.split(b"/*BATCH*/")
    if path.stat().st_size > 128 * 1024**2 or not path.is_file():
        raise ValueError("Неподходящий размер формы")
    html = path.read_bytes()
    if (
        not prefix
        or not suffix
        or not html.startswith(prefix)
        or not html.endswith(suffix)
    ):
        versions = []
        if group in LEGACY:
            versions.extend(
                [
                    LEGACY[group],
                    (
                        15723,
                        13633,
                        "2d1fe8aa2fef8fa18d3c7b4d038d59a8be9c5896b021e3a2ca6d287b0acf6610",
                    ),
                ]
            )
        for a, b, digest in versions:
            if (
                len(html) > a + b
                and hashlib.sha256(html[:a] + b"/*BATCH*/" + html[-b:]).hexdigest()
                == digest
            ):
                prefix, suffix = html[:a], html[-b:]
                break
        else:
            raise ValueError("Форма отличается от проверенного шаблона")
    raw = html[len(prefix) : -len(suffix)].decode("utf-8")
    if "<" in raw:
        raise ValueError("Внутри данных формы обнаружена разметка")
    obj = json.loads(raw, object_pairs_hook=unique)
    if (
        type(obj) is not dict
        or type(obj.get("version")) is not int
        or obj["version"] != 1
        or not isinstance(obj.get("key"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", obj["key"])
    ):
        raise ValueError("Неизвестный формат")
    return obj


def inspect_form(path, kind, *, manifest=None, capacity=None):
    _, _, template, group, *_ = FORMS[kind]
    data = packet(
        path, (BASE / template).read_bytes(), group if kind != "bspb" else "single-cell"
    )
    expected = {
        "ubrr": "rko-passages",
        "vtb": "rko-sheet-rows",
        "bspb": "rko-single-cell",
    }.get(kind)
    if data.get("subject") != expected:
        raise ValueError("Неожиданная тема")
    fields = [group, "clauses", "pairs"] if kind == "terms" else [group]
    counts = []
    ids = set()
    for name in fields:
        rows = data.get(name)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 50000:
            raise ValueError("Неверный размер раздела")
        for row in rows:
            if (
                type(row) is not dict
                or type(row.get("id")) is not str
                or not 1 <= len(row["id"].encode("utf-8")) <= 1024
                or row["id"] in ids
            ):
                raise ValueError("Не удалось различить карточки")
            ids.add(row["id"])
        counts.append(len(rows))
    if manifest is not None:
        manifest.append(review_check.manifest_item(kind, FORMS[kind][-2], data, fields))
    if capacity is not None:
        capacity.observe(kind, path, data)
    return data["key"], counts


def inventory(root, *, manifest=None, capacity=None):
    if root.resolve() != root or not root.is_dir():
        raise ValueError("Нужна локальная папка")
    rows = []
    seen = set()
    for kind, (area, subdir, *_) in FORMS.items():
        bank = "wb" if kind in {"terms", "rates"} else kind
        for folder in sorted((root / area).glob(bank + "-*")):
            if not re.fullmatch(bank + r"-[0-9]{8}[tT][0-9]{4}", folder.name):
                continue
            file = folder / subdir / "review.html"
            if file.resolve() != file:
                raise ValueError("Ссылки в пути к формам недопустимы")
            if not file.exists():
                continue
            key, counts = inspect_form(file, kind, manifest=manifest, capacity=capacity)
            if key in seen:
                raise ValueError("Пакет встретился повторно")
            seen.add(key)
            rows.append((kind, counts, file.relative_to(root).as_posix()))
    return rows


def summary(rows):
    totals = Counter()
    for kind, counts, _ in rows:
        totals[kind] += sum(counts)
    return {"forms": len(rows), "cards": sum(totals.values()), "byType": dict(totals)}


def render(rows, *, capacity=None):
    items = []
    for kind, counts, href in rows:
        title, hint = FORMS[kind][-2:]
        if len(counts) == 3:
            hint += (
                f" Договоров · {counts[0]}. Положений · {counts[1]}. Пар · {counts[2]}."
            )
        items.append(f"""<li><div><h2><a target="_blank" rel="noreferrer noopener" href="{escape(href, quote=True)}">{escape(title)}</a></h2>
        <p>{escape(hint)}</p></div><strong>{sum(counts)}</strong></li>""")
    info = summary(rows)
    return (
        (BASE / "expert_index.html")
        .read_text()
        .replace(
            "{{CAPACITY}}",
            review_capacity.render(capacity.report()) if capacity else "",
        )
        .replace("{{ITEMS}}", "".join(items))
        .replace("{{TOTAL}}", str(info["cards"]))
        .replace("{{FORMS}}", str(info["forms"]))
    )


def check_output(target, mark, max_size):
    if (
        target.is_symlink()
        or target.exists()
        and (
            not target.is_file()
            or target.stat().st_size > max_size
            or mark not in target.read_text()[:120]
        )
    ):
        raise ValueError("Путь занят другим файлом")


def publish(root=ROOT, *, board_cache=True, with_capacity=False):
    manifest = []
    capacity = review_capacity.Capacity() if with_capacity else None
    rows = inventory(root, manifest=manifest, capacity=capacity)
    report = summary(rows)
    if not rows:
        raise ValueError("Нет готовых форм")
    pages = [
        (
            "qa-review-check.html",
            review_check.MARK,
            32 * 1024**2,
            review_check.render(manifest),
        ),
        ("qa-reviews.html", MARK, 1_000_000, render(rows, capacity=capacity)),
    ]
    for name, mark, limit, page in pages:
        check_output(root / name, mark, limit)
        if len(page.encode("utf-8")) > limit:
            raise ValueError("Слишком много карточек для одной страницы")
    pending = []
    try:
        for name, _, _, page in pages:
            with tempfile.NamedTemporaryFile(
                dir=root, mode="w", encoding="utf-8", delete=False
            ) as fp:
                pending.append((Path(fp.name), root / name))
                fp.write(page)
        for temp, target in pending:
            os.replace(temp, target)
    finally:
        for temp, _ in pending:
            temp.unlink(missing_ok=True)
    if board_cache:
        from planning import board

        board.local_state("reviews", dict(report, at=board.now()))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--capacity",
        action="store_true",
        help="Сверить ссылки на редакции и оценить объём выборки",
    )
    args = parser.parse_args()
    print(json.dumps(publish(with_capacity=args.capacity), sort_keys=True))
