"""Synthetic exercises only. No archive inputs nor application output."""

import argparse
import json
from collections import Counter
from pathlib import Path

from qa.labels import wb_label as w
from qa.news_pool import dump

EXAMPLES = {
    "column": [
        ("Овернайт 1 день (до 15:00)", 1),
        ("Овернайт (с 15:00 до 20:00)", 2),
        ("Овернайт 1 день (с 18:00 до 21:00)", 2),
        ("Овернайт (до 11:00)", 1),
        ("15 дней", 3),
        ("120 дней", 3),
        ("Овернайт на сутки", 4),
        ("Периодичность выплаты процентов", 0),
    ],
    "method": [
        (
            "При сроке между табличными значениями банк применяет метод линейной интерполяции.",
            1,
        ),
        ("Для расчёта ставки используется линейная интерполяция.", 1),
        ("Доступны только сроки из таблицы.", 2),
        ("Промежуточный срок округляют до ближайшего.", 3),
        ("Условия определяются сторонами в заявке.", 4),
        ("Размер вклада в рублях.", 0),
    ],
    "period": [
        ("Ставки по депозитам юридических лиц с 03.02.2023", 1),
        ("Процентные ставки с 21.01.2025 по 31.01.2025", 3),
        ("Ставки в рублях до 03.11.2027", 2),
        ("Проценты годовых", 0),
        ("Ставки на период с 04.06.2026 по 12.06.2026 (вкл.)", 3),
        ("Лицензия от 12.02.2022", 4),
    ],
}


def sample():
    items = []
    for kind, values in EXAMPLES.items():
        for text, answer in values:
            items.append((dict(kind=kind, text=text, rates=[]), answer))
    for values in (
        ["10,04%", "10,40%", "10,44%", "11,40%"],
        ["7,2%", "8,2%", "8,22%"],
        ["0,03%", "0,30%"],
    ):
        for i, t in enumerate(values, 1):
            items.append((dict(kind="rate", text=t, rates=values), i))
    items.append((dict(kind="rate", text="не указано", rates=["4%", "5%"]), 0))
    return {w.identity(q): (q, a) for q, a in items}


def prepare(folder):
    if folder.absolute() != folder.resolve():
        raise ValueError("Нужен локальный каталог без ссылок")
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    table = sample()
    rows = {key: item[0] for key, item in table.items()}
    fingerprint = dump(
        folder / "questions.json", dict(protocol=w.PROTOCOL, questions=rows)
    )
    if w.load_questions(folder, fingerprint) != rows:
        raise ValueError("Изменился пакет упражнений")
    return dict(total=len(rows), sha256=fingerprint)


def compare(folder):
    exercises = sample()
    rows = {k: v[0] for k, v in exercises.items()}
    expected = w.base.sha(w.base.encoded(dict(protocol=w.PROTOCOL, questions=rows)))
    actual = w.load_questions(folder, expected)
    result = {}
    for m in w.base.MODELS:
        grades = w.validated(folder, expected, actual, m)
        kinds = {}
        for key, answer in grades.items():
            row, truth = exercises[key]
            kind = row["kind"]
            counts = kinds.setdefault(kind, Counter())
            counts[
                "correct"
                if truth == answer
                else "abstain"
                if answer is None
                else "error"
            ] += 1
        result[m] = kinds
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "compare"))
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    print(json.dumps((prepare if args.action == "prepare" else compare)(args.folder)))
