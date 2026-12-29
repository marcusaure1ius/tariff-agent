"""A second, stratified local calibration set. It is never an acceptance split."""

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

if __package__:
    from .pilot import MODELS, digest, run
    from .review import build
else:
    from pilot import MODELS, digest, run
    from review import build

# Use section captions rather than answer keys. A missing caption is a gap, not a zero.
QUESTIONS = {
    "rko": [
        (
            "ozon",
            "Обслуживание от",
            "С какой суммы в рублях начинается стоимость обслуживания?",
        ),
        (
            "delo",
            "счёт для бизнеса за",
            "Сколько рублей стоит расчётный счёт в этом предложении?",
        ),
        (
            "tochka",
            "Переводы физлицам до",
            "Какая сумма в месяц доступна без комиссии у переводов физлицам?",
        ),
        ("raif", "за последующие", "Какова цена в рублях за последующие операции?"),
        (
            "bspb",
            "по специальному счету участника закупки",
            "Сколько процентов годовых начисляется на специальный счёт участника закупки?",
        ),
        (
            "sber",
            "Бесплатная подписка продлевается",
            "Какой объём входящих поступлений указан для автопродления подписки?",
        ),
    ],
    "savings": [
        (
            "delo",
            "Зарабатывайте до",
            "Какова верхняя граница годовой ставки по остатку?",
        ),
        ("delo", "Размещение от", "Какой минимальный срок размещения в днях?"),
        ("delo", "Доход от", "Какова нижняя граница доходности в процентах годовых?"),
        (
            "sber",
            "незапланированные траты",
            "Какая годовая ставка на остаток названа именно в данном фрагменте?",
        ),
        (
            "sber",
            "от входящих операций",
            "Какой минимальный процент поступлений можно перечислить автоматически?",
        ),
        (
            "ubrr",
            "на остатки на счетах",
            "Какова ставка начисления процентов на остаток?",
        ),
    ],
    "deposit": [
        (
            "sber",
            "Для новых клиентов по депозиту",
            "Какова максимальная доходность для новых клиентов с плавающей ставкой?",
        ),
        ("tbank", "Пусть деньги работают", "Каков минимальный срок в днях?"),
        ("tochka", "Вносите от", "Назови минимальную сумму вклада в рублях."),
        (
            "modul",
            "Ставка по депозиту станет",
            "Какой будет процент после досрочного закрытия?",
        ),
        (
            "modul",
            "Для депозитов в юанях",
            "Указана ли конкретная минимальная сумма в юанях?",
        ),
        (
            "uralsib",
            "от первоначальной суммы размещения",
            "Какой процент от первоначальной суммы ограничивает операцию?",
        ),
        (
            "delo",
            "с повышенной доходностью от",
            "Какой минимальный взнос требуется для повышенной доходности?",
        ),
    ],
    "overnight": [
        (
            "tochka",
            "Если сумма на счёте меньше",
            "Ниже какого порога средства не перейдут на депозит?",
        ),
        ("tochka", "Вернём деньги до", "До какого времени должны вернуться средства?"),
        ("tbank", "Принимаем до", "До какого времени принимают средства?"),
        ("tbank", "зачисляем в", "В какое время зачисляют сумму с процентами?"),
        (
            "tbank",
            "Максимальная ставка",
            "Какова максимальная ставка в процентах годовых?",
        ),
        ("tbank", "Минимальная сумма", "Какова минимальная сумма размещения в рублях?"),
        ("uralsib", "Возврат средств до", "До какого времени возвращают средства?"),
    ],
    "tax": [
        (
            "sber",
            "настроить автопополнение от",
            "Какую наименьшую долю поступления можно откладывать?",
        ),
        (
            "bspb",
            "Процентные ставки на минимальный остаток",
            "Какая годовая ставка действует для остатка в 300 тысяч рублей?",
        ),
        (
            "bspb",
            "Процентные ставки на минимальный остаток",
            "При каком минимальном остатке начинает начисляться доход?",
        ),
        (
            "bspb",
            "Процентные ставки на минимальный остаток",
            "Какая годовая ставка действует для остатка в миллион рублей?",
        ),
        (
            "tbank",
            "менять процент накопления",
            "В начале месяца какой процент накопления выбран в примере?",
        ),
        (
            "tochka",
            "дополнительные страховые взносы",
            "Какой процент дохода свыше порога уходит на дополнительные взносы?",
        ),
        (
            "raif",
            "копил",
            "Какую доходность остатка в процентах годовых гарантирует этот фрагмент?",
        ),
    ],
}


def collect(root):
    pages = {}
    for file in sorted(root.glob("*/*.json")):
        if file.stem == "summary":
            continue
        for r in json.loads(file.read_text()):
            if (
                r.get("category") not in QUESTIONS
                or r.get("fmt") != "html"
                or r.get("status") != "matched"
            ):
                continue
            u = urlsplit(r["url"])
            if u.scheme != "https" or not u.hostname or u.username or u.password:
                raise ValueError("Ожидалась открытая страница")
            key = r["digest"]
            if len(key) != 64 or not all(c in "0123456789abcdef" for c in key):
                raise ValueError("Некорректная контрольная сумма")
            raw = (file.parent / key).read_bytes()
            if digest(raw) != key:
                raise ValueError("Редакция изменилась")
            soup = BeautifulSoup(raw, "html.parser")
            for tag in soup.select("style,script,noscript,template"):
                tag.decompose()
            text = " ".join(" ".join(soup.stripped_strings).split())
            pages.setdefault((r["bank"], r["category"]), {})[r["url"]] = (r, text)
            # In the discovery snapshot a URL shared by two products is downloaded once.
            secondary = {
                ("sber", "https://www.sberbank.ru/ru/s_m_business/deposits/moneybox"): (
                    "tax",
                    "savings",
                ),
                ("uralsib", "https://uralsib.ru/business/depozity"): (
                    "deposit",
                    "overnight",
                ),
            }
            for topic in secondary.get((r["bank"], r["url"].rstrip("/")), ()):
                pages.setdefault((r["bank"], topic), {})[r["url"]] = (r, text)
    rows = []
    missing = []
    for product, items in QUESTIONS.items():
        for bank, caption, question in items:
            candidates = pages.get((bank, product), {})
            for url in sorted(candidates):
                item, text = candidates[url]
                idx = text.casefold().find(caption.casefold())
                if idx < 0:
                    continue
                rows.append(
                    dict(
                        split="tuning",
                        id=digest((item["digest"] + question).encode()),
                        bank=bank,
                        product=product,
                        question=question,
                        source=text[max(0, idx - 86) : idx + 250],
                        url=url,
                        at=item["at"],
                        revision=item["digest"],
                    )
                )
                break
            else:
                missing.append(dict(bank=bank, product=product, question=question))
    return rows, missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot", type=Path)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--label", action="store_true")
    args = ap.parse_args()
    rows, missing = collect(args.snapshot)
    if not rows:
        raise ValueError("Нет образцов")
    args.folder.mkdir(exist_ok=True, parents=True)
    for name, values in [("questions", rows), ("missing", missing)]:
        path = args.folder / (name + ".json")
        text = json.dumps(values, ensure_ascii=False, indent=2)
        if path.exists() and path.read_text() != text:
            raise ValueError("Состав изменился. Нужна другая папка.")
        if not path.exists():
            path.write_text(text)
    print(
        len(rows),
        "вопросов,",
        len(set(r["revision"] for r in rows)),
        "редакций,",
        len(missing),
        "пропусков",
    )
    if args.label:
        for name in MODELS:
            run(name, rows, args.folder, True)
        print(build(args.folder))


if __name__ == "__main__":
    main()
