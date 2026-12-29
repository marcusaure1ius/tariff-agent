"""Default Russian five-day calendar for scenario dates. Bank-specific rules take precedence."""

from dataclasses import dataclass
from datetime import date, timedelta

DAY = timedelta(days=1)

# Only days that deviate from a Mon–Fri week. Non-working weekends remain weekends.
REFERENCES = {
    2025: (
        "04.10.2024 № 1335",
        "https://www.consultant.ru/document/cons_doc_LAW_487367/",
    ),
    2026: (
        "24.09.2025 № 1466",
        "https://www.consultant.ru/document/cons_doc_LAW_515170/",
    ),
    2027: ("17.09.2026 № 1187", "https://base.garant.ru/414931980/"),
}
CLOSED = {
    2025: {501, 502, 508, 509, 612, 613, 1103, 1104, 1231},
    2026: {109, 223, 309, 501, 511, 612, 1104, 1231},
    2027: {222, 223, 308, 503, 510, 614, 1104, 1105, 1231},
}
OPEN = {date(2025, 11, 1), date(2027, 2, 20)}


class CalendarMissing(ValueError):
    """A missing holiday calendar cannot be treated as a set of ordinary weekdays."""


@dataclass(frozen=True)
class Calendar:
    closed: frozenset[date] = frozenset()
    opened: frozenset[date] = frozenset()

    def __post_init__(self):
        if self.closed & self.opened:
            raise ValueError("День указан и как рабочий, и как нерабочий")

    def working(self, day: date) -> bool:
        if day in self.closed:
            return False
        if day in self.opened or day in OPEN:
            return True
        if day.year not in CLOSED:
            raise CalendarMissing(f"Нужен календарь рабочих дней на {day.year} год")
        return (
            day.weekday() < 5
            and (day.month != 1 or day.day > 8)
            and day.month * 100 + day.day not in CLOSED[day.year]
        )

    def following(self, day: date) -> date:
        while not self.working(day):
            day += DAY
        return day

    def next(self, day: date) -> date:
        return self.following(day + DAY)


DEFAULT = Calendar()
