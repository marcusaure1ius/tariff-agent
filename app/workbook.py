"""Explicit column and footnote joins for published BSPB package workbooks."""

import re

from openpyxl.utils import get_column_letter

from . import package_fees
from .reading import FEE, scalar

MARKS = re.compile(r"\((\d{1,3})\)")
RUB = re.compile(
    r"^(\d+(?: \d{3})*(?:[.,]\d+)?)\s*(?:рублей|рубля|рубль|руб\.?|₽)$", re.I
)


def packages(pages, notes):
    sheet = "Пакеты услуг"
    rows = {k: t for k, t in pages.items() if k.startswith(sheet + " · строка ")}
    header, columns = next(
        ((k, v.split(" | ")) for k, v in rows.items() if v.count("Деловой.") >= 2),
        ("", []),
    )
    if not columns:
        return []
    output = []
    section = None
    for loc, line in rows.items():
        cells = line.split(" | ")
        if len(cells) < 2:
            continue
        name = cells[1].strip()
        if cells[0] == "1.1.1.02.22" and "на счета, открытые в Банке" in name:
            section = (loc, line)
        elif cells[0]:
            section = None
        if cells[0] == "1.1.1.01.08" and "за 1 календарный месяц" in name:
            service = "monthly"
            typ, period, unit, segment = "Стандарт", "месяц", "₽/мес.", ""
        elif (
            cells[0] == "1.1.1.01.01"
            and name == "Открытие расчетного счета в валюте РФ"
        ):
            service = "opening"
            typ, period, unit, segment = "Стандарт", "открытие", "₽", ""
        elif cells[0] == "1.1.9.09.61" and name.startswith(
            "SMS – информирование о счетах"
        ):
            service = "notifications"
            typ, period, unit, segment = "Стандарт", "месяц", "₽/мес.", ""
        elif (
            name.casefold()
            == "переводы со счета коммерческой корпоративной организации на счета физических лиц"
            and section
        ):
            service = "person"
            typ, period, unit, segment = (
                "Внутри банка · коммерческие организации",
                "операция",
                "%",
                "ЮЛ",
            )
        else:
            continue
        for i, label in enumerate(columns):
            if not label.startswith("Деловой.") or i >= len(cells):
                continue
            cell = cells[i].strip()
            value = MARKS.sub("", cell).strip()
            if service == "monthly" and cell.endswith(", (33)"):
                value = value.removesuffix(",").strip()
            if service == "notifications":
                value = value.removesuffix(" в месяц")
            if value.casefold() == "бесплатно":
                amount = 0
            elif service == "person" and (
                m := FEE.fullmatch(value.removesuffix(" от суммы перевода"))
            ):
                amount = scalar(m[1])
                if amount is None or amount > 100:
                    continue
            elif service != "person" and (m := RUB.fullmatch(value)):
                amount = scalar(m[1])
            else:
                continue
            column = get_column_letter(i + 1)
            pos = loc.rsplit(" ", 1)[1]
            row = dict(
                service=service,
                plan=MARKS.sub("", label).strip(),
                loc=loc,
                quote=line,
                clause=cells[0] or "1.1.1.02.22",
                cell=column + pos,
                cellText=cell,
                segment=segment,
                period=period,
                unit=unit,
                variant=typ,
                amount=amount,
                context=[dict(field="plan", loc=header, quote=label, column=column)],
                approved=False,
            )
            if service == "person":
                row["context"].append(
                    dict(field="variant", loc=section[0], quote=section[1])
                )
            for mark in dict.fromkeys(MARKS.findall(label + " " + cell)):
                marker = "(" + mark + ")"
                matches = notes[sheet, marker]
                if len(matches) != 1:
                    row["needsContext"] = (
                        "Не удалось установить применимость сноски " + marker
                    )
                else:
                    where, note = matches[0]
                    row.setdefault("footnotes", []).append(
                        dict(loc=where, marker=marker, quote=note)
                    )
            if row.get("footnotes"):
                row["exception"] = "\n".join(x["quote"] for x in row["footnotes"])
            package_fees.annotate(row, pages)
            output.append(row)
    return output
