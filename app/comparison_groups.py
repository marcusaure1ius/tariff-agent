"""Reusable bank cohorts. Store a copy of the members with each saved task."""

import re

from . import sources

PRESETS = (
    (
        "market",
        "Весь рынок",
        tuple(sources.BANKS),
        r"по всему рынку|весь рынок|у всех банков",
    ),
    (
        "key",
        "Ключевые конкуренты",
        ("alfa", "sber", "tbank", "tochka", "vtb", "psb"),
        r"(?:основн|ключев)\w+\s+конкурент\w*",
    ),
    (
        "digital",
        "Цифровые банки",
        ("alfa", "tbank", "tochka", "modul", "delo", "ozon", "wb"),
        r"цифров\w+\s+банк\w*",
    ),
    (
        "marketplaces",
        "Банки маркетплейсов",
        ("alfa", "ozon", "wb"),
        r"банк\w+\s+маркетплейс\w*",
    ),
)


def presets():
    return [
        dict(id=key, name=name, banks=list(banks)) for key, name, banks, _ in PRESETS
    ]


def match(text):
    hits = [
        (name, list(banks))
        for _, name, banks, pattern in PRESETS
        if re.search(pattern, text, re.I)
    ]
    # Ambiguous requests remain editable without merging two different cohorts.
    return hits[0] if len(hits) == 1 else ("", [])
