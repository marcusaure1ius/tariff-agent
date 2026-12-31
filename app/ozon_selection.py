"""Match a published deposit band. Do not use it to calculate income or rank."""

from datetime import date


def band(notice, days, amount=None):
    if amount is not None and amount < notice["minimumRub"]:
        return dict(note="Для размещения нужно не менее 1 000 ₽.")
    for number, row in enumerate(notice["termBands"]):
        if row["first"] <= days <= row["last"]:
            return dict(index=number, days=days)
    return dict(note="В таблице есть сроки от 3 до 364 дней включительно.")


def selection(notice, scenario):
    if (
        scenario.product != "deposit"
        or scenario.currency != "RUB"
        or scenario.start < date.fromisoformat(notice["appliesFrom"])
    ):
        return dict(note="В этой таблице нет подходящего условия для сценария.")
    if scenario.promo:
        return dict(note="Для акции ставку нужно сверить с её отдельными правилами.")
    result = band(notice, scenario.days, scenario.amount)
    if "index" not in result or not scenario.early:
        return result
    return dict(
        note=f"В сценарии выбран досрочный возврат. В строке о фактическом закрытии указано {notice['onClosure']}% годовых. "
        "Проверьте право на возврат и порядок перерасчёта по договору."
    )
