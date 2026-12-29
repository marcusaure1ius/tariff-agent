"""Parse an explicit registration request. The agent can propose, the API commits."""

import hashlib
import ipaddress
import re
from urllib.parse import urlsplit

from .browser import valid_url
from .sources import canonical, inventory, owner, registry

INTENT = re.compile(
    r"^(?:пожалуйста[,\s]+)?(?:добавь(?:те)?|подключи(?:те)?|зарегистрируй(?:те)?)\s+",
    re.I,
)
URL = re.compile(r"https?://[^\s<>«»\"]+", re.I)


def request(question, state):
    q = question.strip()
    intent = INTENT.match(q)
    items = URL.findall(q)
    if not intent or not (items or re.search(r"банк|источник|пресс.центр", q, re.I)):
        return None
    if len(items) != 1:
        return dict(
            text="Укажите название и одну официальную ссылку HTTPS. Например, «Добавь банк Хлынов https://www.bank-hlynov.ru/business/rko-dlya-biznesa/»."
        )
    url = items[0].rstrip(".,;)")
    if not valid_url(url):
        return dict(text="Нужен публичный адрес HTTPS без логина и пароля.")
    host = urlsplit(url).hostname
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return dict(text="Укажите официальный домен банка.")
    known = owner(state, url)
    banks = registry(state)
    title = q[intent.end() : q.index(items[0])].strip(' .,«»:—"')
    title = re.sub(
        r"^(?:в (?:реестр|мониторинг) )?(?:(?:новый |нового )?(?:банк|источник|пресс[- ]центр|сборник|каталог|тарифы)(?: банка)?\s+)?",
        "",
        title,
        flags=re.I,
    ).strip(' «»"')
    if known:
        name = banks[known][0]
        if title and any(
            title.casefold() in (k, label.casefold()) and k != known
            for k, (label, _) in banks.items()
        ):
            return dict(
                text=f"Название и домен расходятся. Домен закреплён за банком «{name}». Проверьте ссылку."
            )
        for row in inventory(state, known):
            if canonical(url) == canonical(row["url"]) and not (
                row["region"] or row["segment"]
            ):
                return dict(
                    text=f"Банк «{name}» и этот источник уже в реестре. Повторная запись не нужна.",
                    refs=[dict(row, bank=known, n=1)],
                    created=False,
                )
        key = known
    else:
        if (
            not title
            or len(title) > 100
            or title.casefold() in ("банк", "источник", "сборник")
        ):
            return dict(
                text="Укажите название банка перед ссылкой на его официальный сайт."
            )
        if any(
            title.casefold() in (key, info[0].casefold()) for key, info in banks.items()
        ):
            return dict(
                text="У этого банка в реестре другой домен. Проверьте официальный адрес."
            )
        name = title
        key = (
            "bank_"
            + hashlib.sha256(host.removeprefix("www.").encode()).hexdigest()[:12]
        )
    kind = (
        "press"
        if re.search("пресс|новости|/news|/press", q, re.I)
        else "file"
        if re.search(r"\.(?:pdf|xlsx?)$", urlsplit(url).path, re.I)
        or re.search("сборник", q, re.I)
        else "catalog"
        if re.search("каталог", q, re.I)
        else "page"
    )
    return dict(
        text=f"Добавить источник банка «{name}» в общий реестр? Подтвердите, что {host} принадлежит банку и ссылка ведёт на открытые данные.",
        proposal=dict(bank=key, name=name, kind=kind, url=url),
    )
