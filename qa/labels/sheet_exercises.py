"""Synthetic practice rows only. Never an independent measure of production quality."""

from qa.labels import sheet_label as label

FIXTURES = (
    (["", "", ""], 0),
    (["", "", "По условиям раздела 4"], 0),
    (["Согласно договору", "", ""], 0),
    (["", "Без комиссии", ""], 1),
    (["Не взимается", "", ""], 1),
    (["0 рублей в месяц", "", ""], 1),
    (["2100 руб. ежемесячно", "", ""], 2),
    (["", "290 ₽ / месяц", ""], 2),
    (["", "", "5 500 рублей за полгода"], 2),
    (["1% от оборота", "", ""], 3),
    (["", "2,1 % от суммы всех поступлений", ""], 3),
    (["", "", "0,15 %"], 3),
    (["350 рублей в месяц", "", "3150 рублей в год"], 4),
    (["Бесплатно при обороте от 70 000 рублей, иначе 500 рублей", "", ""], 4),
    (["Первый месяц 0 ₽", "Со второго месяца 200 ₽", ""], 4),
)


def practice():
    rows = {}
    expected = {}
    for vals, choice in FIXTURES:
        row = dict(
            context="Тестовый пакет", label="Стоимость пакета услуг", values=vals
        )
        key = label.identity(row)
        rows[key] = row
        expected[key] = choice
    packet = dict(protocol=label.PROTOCOL, questions=rows)
    return label.base.encoded(packet), expected
