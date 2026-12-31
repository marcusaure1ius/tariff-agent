"""Unseen synthetic dictation controls for decoder changes. No transcript persistence."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import time
import wave
from collections import Counter
from pathlib import Path

from asr.decoder import Decoder

# Frozen after the nine calibration prompts, before comparing beams on this set.
# Each entry has text, all expected digit sequences in order and key entities.
# Repeated speeds test stability and are not independent observations.
CONTROL = (
    (
        "Сверь предложения Точки и ВТБ по овернайтам до пятницы.",
        "",
        ("Точка", "ВТБ", "овернайт"),
    ),
    ("Какие банки снизили комиссию за РКО в Санкт-Петербурге?", "", ("РКО",)),
    (
        "Следи за ставкой по накопительному счёту в Сбере.",
        "",
        ("Сбер", "накопительный"),
    ),
    ("Что случилось с налоговой копилкой у Альфа-Банка?", "", ("Альфа", "копилка")),
    ("Подготовь сводку по депозитам на тринадцать дней.", "13", ("депозит",)),
    ("Покажи на графике динамику за сорок пять дней для Т-Банка.", "45", ("Т-Банк",)),
    ("В какую тройку вошёл банк по стоимости обслуживания?", "", ("тройка",)),
    (
        "Мне нужны ставки овернайт для бизнеса на двенадцать миллионов.",
        "12",
        ("овернайт",),
    ),
    (
        "Если комиссия превысит ноль целых пять десятых процента, напомни мне.",
        "0 5",
        (),
    ),
    (
        "Новая ставка по депозиту составила пятнадцать с половиной процентов.",
        "15 5",
        ("депозит",),
    ),
    ("Сравни тарифы РКО у Сбера и ВТБ для малого бизнеса.", "", ("РКО", "Сбер", "ВТБ")),
    (
        "Уведоми, когда Точка выйдет из пятёрки лидеров по депозитам.",
        "",
        ("Точка", "пятёрка", "депозит"),
    ),
    ("Какие условия на девяносто дней по вкладам для компаний?", "90", ("вклад",)),
    (
        "Плата за ведение счёта выросла с пятисот рублей до семисот рублей.",
        "500 700",
        (),
    ),
    ("Кто предлагает размещение на ночь под восемь процентов?", "8", ()),
    (
        "У Альфа-Банка и ВТБ разные условия по накопительным счетам.",
        "",
        ("Альфа", "ВТБ", "накопительный"),
    ),
    (
        "Покажи тариф при объёме переводов сто пятьдесят тысяч рублей в месяц.",
        "150",
        (),
    ),
    ("Стоимость операции равна девятнадцати рублям.", "19", ()),
    ("Проверь, есть ли изменения по комиссиям за выдачу наличных.", "", ()),
    ("Собери новости про запуск новых сервисов для малого бизнеса.", "", ()),
    ("Добавь описание из строки выше в сводный отчёт.", "", ()),
    ("Обнови информацию о сроках строительства офиса.", "", ()),
    ("Укажи данные юридического лица и выдели новую строку.", "", ()),
    ("Вчера прошла встреча редакции с предпринимателями.", "", ()),
)

TERMS = {
    "Точка": r"\bточк[аиуе]\b",
    "ВТБ": r"\bвтб\b",
    "овернайт": r"\bовернайт",
    "РКО": r"\bр\s*к\s*о\b",
    "Сбер": r"\bсбер",
    "накопительный": r"\bнакопительн",
    "Альфа": r"\bальф",
    "копилка": r"\bкопилк",
    "депозит": r"\bдепозит",
    "Т-Банк": r"\bт[- ]?банк",
    "тройка": r"\bтройк",
    "пятёрка": r"\bпят[её]рк",
    "вклад": r"\bвклад",
}
SPEEDS = (154, 187)
UNITS = {
    "13": r"\b13\s+дней\b",
    "45": r"\b45\s+дней\b",
    "90": r"\b90\s+дней\b",
    "12": r"\b12(?:\s+(?:миллионов|млн)\b|\s?000\s?000\b)",
    "0 5": r"(?<![-−\d.,])0[,.]5\s*(?:%|процента\b)",
    "15 5": r"(?<![-−\d.,])15[,.]5\s*(?:%|процентов\b)",
    "500 700": r"\b500\s*(?:рублей\b|₽)\s+до\s+700\s*(?:рублей\b|₽)",
    "8": r"(?<![-−\d.,])8\s*(?:%|процентов\b)",
    "150": r"\b150(?:\s*(?:тысяч|тыс\.?)|\s?000)\s*(?:рублей\b|₽)",
    "19": r"\b19\s*(?:рублям\b|рублей\b|₽)",
}


def compare(text, numbers, entities):
    heard = {term for term, pat in TERMS.items() if re.search(pat, text, re.I)}
    digits = re.findall(r"\d+", text)
    # Recognisers can emit either "150 тысяч" or "150 000".
    if numbers == "150" and digits in (["150000"], ["150", "000"]):
        digits = ["150"]
    if numbers == "12" and digits in (["12000000"], ["12", "000", "000"]):
        digits = ["12"]
    unit_error = bool(numbers and not re.search(UNITS[numbers], text, re.I))
    if re.search(r"[-−]\s*\d|\bминус\s+\d", text, re.I):
        unit_error = True
    return dict(
        unitMismatch=unit_error,
        missed=sorted(set(entities) - heard),
        added=sorted(heard - set(entities)),
        digitMismatch=digits != numbers.split(),
    )


def clips():
    with tempfile.TemporaryDirectory() as tmp:
        for index, (phrase, numbers, terms) in enumerate(CONTROL):
            for speed in SPEEDS:
                aiff = Path(tmp) / f"{index}-{speed}.aiff"
                wav = aiff.with_suffix(".wav")
                subprocess.run(
                    ["say", "-v", "Milena", "-r", str(speed), "-o", str(aiff), phrase],
                    check=True,
                )
                subprocess.run(
                    [
                        "afconvert",
                        "-f",
                        "WAVE",
                        "-d",
                        "LEI16@16000",
                        "-c",
                        "1",
                        str(aiff),
                        str(wav),
                    ],
                    check=True,
                )
                with wave.open(str(wav)) as f:
                    assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (
                        1,
                        2,
                        16000,
                    )
                    pcm = f.readframes(f.getnframes())
                    if not 8_000 <= len(pcm) <= 2_880_000 or len(pcm) % 2:
                        raise ValueError(
                            "Некорректная длительность синтезированной фразы"
                        )
                    yield (f"{index + 1}-{speed}", numbers, terms, pcm)


def experiment(library, models):
    data = list(clips())
    inputs = hashlib.sha256(b"".join(x[-1] for x in data)).hexdigest()
    result = {}
    for width in (3, 2):
        engine = Decoder(library, models, beam=width)
        start = time.monotonic()
        try:
            checks = {
                key: compare(engine.transcribe(pcm), digits, terms)
                for key, digits, terms, pcm in data
            }
        finally:
            engine.close()
        counts = Counter(k for c in checks.values() for k, v in c.items() if v)
        result[width] = dict(
            seconds=round(time.monotonic() - start, 2),
            issues=dict(counts),
            samples=checks,
        )
    return dict(
        input=inputs,
        total=len(data),
        results=result,
        regressions=regressed(result[3]["samples"], result[2]["samples"]),
    )


def regressed(before, after):
    if not before or before.keys() != after.keys():
        raise ValueError("Нужны два прогона на всех одинаковых записях")

    def new(left, right):
        if isinstance(left, list):
            return bool(set(right) - set(left))
        return right and not left

    return {
        name: [key for key in before if new(before[key][name], after[key][name])]
        for name in ("digitMismatch", "unitMismatch", "added", "missed")
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("library", type=Path)
    parser.add_argument("models", type=Path)
    args = parser.parse_args()
    print(json.dumps(experiment(args.library, args.models), ensure_ascii=False))
