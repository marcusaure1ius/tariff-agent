"""A disposable, fully synthetic exercise for the two offline classifiers."""

import argparse
import json
from collections import Counter
from pathlib import Path

from qa.labels import bspb_label as label
from qa.news_pool import digest, dump, encoded

CASES = {
    "service": [
        ("Стоимость ежемесячного обслуживания расчётного счёта", 1),
        ("Выдача наличных в кассе отделения", 2),
        ("Исполнение поручений о перечислении средств физическим лицам", 3),
        ("Переводы в адрес юридического лица", 4),
        ("Действует до отмены", 0),
        ("Комиссия за обслуживание пакета «Ветер»", 1),
        ("Обналичивание средств в банкоматах сети партнёров", 2),
        ("Платёж в пользу физического лица со счёта организации", 3),
        ("Приём наличных денег с зачислением на счёт", 4),
        ("Оплата других операций по договору", 0),
        ("Ведение счёта в иностранной валюте", 1),
        ("Снятие средств наличными с бизнес-карты", 2),
        ("Перевод на личный счёт гражданина РФ", 3),
        ("Выпуск дополнительной бизнес-карты", 4),
        ("Согласно разделу 5", 0),
    ],
    "fee": [
        ("В сумме не более 200 000 руб. за расчётный период", 0),
        ("Без комиссии", 1),
        ("Плата за пакет составляет 820 руб. в месяц", 2),
        ("0,6 процента от суммы платежа", 3),
        ("1,25 % от суммы, но не более 900 руб.", 4),
        ("См. действующие тарифы", 0),
        ("Услуга предоставляется бесплатно", 1),
        ("85 рублей за каждое распоряжение", 2),
        ("2 % от суммы выдачи", 3),
        ("Не взимается при наличии подписки", 4),
        ("50000", 0),
        ("Банк не берёт плату за эту услугу", 1),
        ("Стоимость проведения одной операции — 49 рублей", 2),
        ("Тариф за перевод составляет 0,8 %", 3),
        ("0 рублей до конца первого месяца, далее 1250 руб.", 4),
    ],
}


CONTROL = {
    "service": [
        ("Обслуживание расчётного счёта клиента в дистанционном канале", 1),
        ("Получение наличных денежных средств по бизнес-карте", 2),
        ("Безналичное перечисление денег в пользу физических лиц", 3),
        ("Зачисление внесённых через банкомат наличных", 4),
        ("Суммы указаны в рублях", 0),
        ("Ежемесячная плата за пакет услуг «Стартовый»", 1),
        ("Выдача из кассы наличных по заявке компании", 2),
        ("Платежи в адрес физлиц в сторонних банках", 3),
        ("Оплата выпуска второй карты", 4),
        ("См. также специальный раздел", 0),
        ("Ведение банковского счёта с использованием интернет-банка", 1),
        ("Выдача наличных на командировочные расходы", 2),
        ("Перевод со счёта юридического лица гражданину РФ", 3),
        ("Прием наличных через кассу офиса", 4),
        ("Снятие наличных и ежемесячное обслуживание счёта", 0),
    ],
    "fee": [
        ("Не более десяти распоряжений в день", 0),
        ("Плата за операцию равна нулю", 1),
        ("Единовременно взимается 125 руб.", 2),
        ("0,25 процента от объёма зачисления", 3),
        ("Бесплатно для клиентов с подпиской", 4),
        ("Перечисления на сумму свыше 50 000 руб.", 0),
        ("Ежемесячная стоимость 0 ₽", 1),
        ("Банк удерживает комиссию 29 руб. за каждый перевод", 2),
        ("Вознаграждение за операцию — 0,3 %", 3),
        ("Комиссия 2 % и дополнительно 130 руб.", 4),
        ("Ставка согласовывается отдельно", 0),
        ("Плата отсутствует", 1),
        ("Фиксированная плата 1800 рублей в год", 2),
        ("Взимается 1,8 % от суммы снятия", 3),
        ("Для первых пяти поручений тариф 0 ₽, для остальных — 65 ₽", 4),
    ],
}


def sample(cases=CASES):
    questions = {}
    correct = {}
    for kind, items in cases.items():
        for text, expected in items:
            row = dict(kind=kind, text=text)
            key = label.packet.identity(row)
            if key in questions or text in {s for s, _ in label.EXAMPLES[kind]}:
                raise ValueError("Совпадение с примером")
            questions[key] = row
            correct[key] = expected
    return dict(protocol=label.PROTOCOL, questions=questions), correct


def run(folder, report, control=False):
    batch, correct = sample(CONTROL if control else CASES)
    expected = digest(encoded(batch))
    if not report:
        folder.mkdir(exist_ok=False, mode=0o700)
        dump(folder / "questions.json", batch)
    rows = label.packet.load(folder, expected)
    result = dict(eligible=False, questions=expected, count=len(rows))
    if report:
        votes = [
            label.packet.validated(folder, expected, rows, m) for m in label.base.MODELS
        ]
        result["groups"] = {}
        for kind in CASES:
            totals = Counter()
            for key, row in rows.items():
                if row["kind"] != kind:
                    continue
                a, b = (v[key] for v in votes)
                if a is None or b is None:
                    totals["uncertain"] += 1
                elif a != b:
                    totals["dispute"] += 1
                elif a != correct[key]:
                    totals["both_wrong"] += 1
                else:
                    totals["both_correct"] += 1
            result["groups"][kind] = dict(totals)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--report", action="store_true")
    p.add_argument("--control", action="store_true")
    opt = p.parse_args()
    print(json.dumps(run(opt.folder, opt.report, opt.control), sort_keys=True))
