"""Run a blinded rehearsal on invented examples before freezing the document design."""

import argparse
import json
from collections import Counter
from pathlib import Path

from qa.labels import condition_label as label
from qa.news_pool import digest, dump, encoded

SYNTHETIC = {
    "validity": [
        ("Действует с 21.03.2023 года", 1),
        ("Действует по 15.07.2023 включительно", 2),
        ("Введено в действие с 3 августа 2022 года", 1),
        ("Условия действуют с 02.02.2021 до 17.08.2022", 3),
        ("Банк зарегистрирован 08.02.1994", 4),
        ("Условия действуют", 0),
    ],
    "plan": [
        ("Наименование продукта Депозит «Овернайт»", 2),
        ("Наименование продукта Депозит «Классический»", 1),
        ("Вклады «Овернайт», «Классический»", 3),
        ("Вклад «Гибкий»", 4),
        ("Срочный вклад, название не указано", 0),
        ("Бизнес-депозит Классический", 1),
    ],
    "boundary": [
        ("Минимальная сумма депозита 19 000,00 рублей", 1),
        ("Максимальная сумма депозита 38 000 000 рублей", 2),
        ("Размер депозита от 9 до 30 млн ₽", 3),
        ("Размер комиссии 43 рубля", 4),
        ("Вклад не менее 9000 рублей", 1),
        ("Сумма размещения", 0),
    ],
    "maturity": [
        ("Срок депозита 1 сутки", 1),
        ("Срок депозита составляет 31 день", 2),
        ("Срок депозита от 5 до 210 дней", 3),
        ("Срок депозита устанавливается банком в договоре с вкладчиком", 4),
        ("Продолжительность размещения определяется соглашением", 4),
        ("Срок подачи заявления 12 дней", 0),
    ],
    "option": [
        ("Расходные операции Не предусмотрены", 1),
        ("Пополнение депозита Предусмотрено", 2),
        ("Пополнение депозита допускается до 10-го дня", 3),
        ("Пролонгация депозита Не предусмотрена", 1),
        ("Пополнение депозита", 0),
        ("Снятие разрешено", 2),
    ],
    "early": [
        (
            "Досрочное расторжение депозитного договора допускается по инициативе вкладчика при условии согласия банка",
            3,
        ),
        ("Досрочное расторжение допускается исключительно по соглашению сторон", 3),
        ("Вкладчик вправе забрать депозит досрочно, согласие банка не требуется", 2),
        ("Возврат до срока по требованию вкладчика запрещён", 1),
        ("При досрочном расторжении начисления пересчитываются", 0),
        ("Досрочное расторжение не допускается", 1),
    ],
}


def build():
    questions, answers = {}, {}
    for kind, examples in SYNTHETIC.items():
        for text, answer in examples:
            row = dict(kind=kind, text=text)
            key = label.packet.identity(row)
            if key in answers or any(text == s for s, _ in label.EXAMPLES[kind]):
                raise ValueError("Повтор примера")
            questions[key] = row
            answers[key] = answer
    return dict(protocol=label.PROTOCOL, questions=questions), answers


def run(folder, report):
    tasks, answers = build()
    expected = digest(encoded(tasks))
    if not report:
        folder.mkdir(exist_ok=False, mode=0o700)
        dump(folder / "questions.json", tasks)
    rows = label.packet.load(folder, expected)
    summary = dict(questions=expected, total=len(rows), eligible=False)
    if report:
        counts = {}
        for model in label.base.MODELS:
            votes = label.packet.validated(folder, expected, rows, model)
            stats = {}
            for key, value in votes.items():
                result = (
                    "abstain"
                    if value is None
                    else "right"
                    if answers[key] == value
                    else "wrong"
                )
                stats.setdefault(rows[key]["kind"], Counter())[result] += 1
            counts[model] = stats
        summary["counts"] = counts
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--report", action="store_true")
    a = p.parse_args()
    print(json.dumps(run(a.folder, a.report), sort_keys=True))
