"""Conservative anchors from the official Alfa SME tariff books."""

import re

from .documents import clean


def rows(pages):
    title = pages.get("Стр. 1", "")
    found = re.search(
        r"Пакет услуг «([^»]+)»\s*\(редакция от (\d{2})\.(\d{2})\.(\d{4})", clean(title)
    )
    if not found or "АЛЬФА-БАНК" not in title:
        return
    plan, day, month, year = found.groups()
    for loc, content in pages.items():

        def item(code, match, amount, **details):
            return dict(
                service=code,
                plan=plan,
                loc=loc,
                quote=match.group(),
                approved=False,
                amount=amount,
                revision=f"{year}-{month}-{day}",
                method="parser",
                **details,
            )

        fee = re.search(
            r"1\.3\.19\.1\.\s*Ежемесячное обслуживание \(при неавансовой форме\s+оплаты\)\s+(\d+)\s+руб\. За счет",
            content,
        )
        common = dict(
            clause="1.3.19.1",
            variant="Без аванса",
            period="месяц",
            unit="₽/мес.",
            currency="RUB",
            category="rko",
            name="Ежемесячное обслуживание счёта в валюте РФ",
        )
        if not fee and plan == "Простой":
            fee = re.search(
                r"1\.3\.19\.1\.\s*Ежемесячное обслуживание \(при неавансовой форме\s+оплаты\)\s+(0) руб\.",
                content,
            )
            common["exception"] = (
                "Рассмотрите отдельно комиссию за зачисление средств. Нулевая ставка за обслуживание не означает нулевую стоимость пакета."
            )
        if fee:
            yield item(
                "monthly",
                fee,
                int(fee[1]),
                note="Проверьте условия применения и исключения раздела 1.3.",
                **common,
            )
        tier = re.search(
            r"1\.3\.19\.1\.\s*Ежемесячное обслуживание \(при неавансовой форме\s+оплаты\)\s+до ([\d ]+) включительно (\d+) руб\.\s+свыше \1 (\d+)\s+руб\. За счет",
            content,
        )
        if tier and "зачисленных средств" in content:
            limit = int(tier[1].replace(" ", ""))
            yield item(
                "monthly",
                tier,
                None,
                tiers=[
                    {
                        "upper": limit,
                        "fixed": int(tier[2]),
                        "condition": "Зачисления за календарный месяц до порога включительно",
                    },
                    {
                        "lower": limit,
                        "fixed": int(tier[3]),
                        "condition": "Зачисления строго выше порога",
                    },
                ],
                exception="Учитываются поступления на основной счёт с исключениями по сноске 6. См. п. 5 раздела 1.3 о закрытии счёта и смене пакета.",
                **common,
            )
        transfer = re.search(
            r"2\.1\.2\.3\. Переводы по распоряжениям Клиентов, полученным по Системе / ИС «Одно окно»[^-]{0,180}- с 1 по (\d+) перевод \(включительно\) 0 руб\.\s+- с (\d+) перевода (\d+) руб\. За каждый перевод",
            content,
        )
        if transfer and int(transfer[1]) + 1 == int(transfer[2]):
            yield item(
                "payment",
                transfer,
                int(transfer[3]),
                limit=int(transfer[1]),
                clause="2.1.2.3",
                category="payments",
                name="Перевод по электронному распоряжению",
                exception="Период по строке 4 приложения № 2. Проверьте ограничения п. 2.1.2 и отдельные условия для физлиц.",
            )
