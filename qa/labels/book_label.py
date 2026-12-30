"""Run one offline classifier on blinded, de-duplicated extracts. No app or registry access."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

if __package__:
    from . import book_words
    from .choices import bound_cache, option_scores, require_space
    from .fetch import MODELS, ROOT
else:
    import book_words
    from choices import bound_cache, option_scores, require_space
    from fetch import MODELS, ROOT

PROTOCOL = "rko-passages-v1"
WEIGHTS = {
    "Qwen3-1.7B-4bit": "6acb5d3eeb63c71654748d35e1de5f3cc1cd1e0c885fe932f20bf81e77ed0b74",
    "granite-4.0-h-1b-4bit": "550fe670834d74dcd80a9ff4fe2207bace440f95d5b242c6eb6fdb03d2bf755e",
}
QUESTIONS = {
    "date": "Что обозначает выделенная дата в этом фрагменте?",
    "fee": "Как указана выделенная плата за ведение счёта в этом фрагменте?",
}
CHOICES = {
    "date": (
        "Данных недостаточно",
        "Начало действия тарифа",
        "Окончание действия тарифа",
        "Дата закона, договора или другого документа",
        "Другое событие",
    ),
    "fee": (
        "Данных недостаточно",
        "Плата не взимается",
        "Фиксированная сумма в рублях",
        "Процент от суммы",
        "Несколько вариантов или условий",
    ),
}
EXAMPLES = {
    "date": """Текст: На основании указа от 【14.04.2023】 № 51
Ответ: 3
Текст: Тариф действует по 【19.10.2025】 включительно
Ответ: 2
Текст: Переводы по этим тарифам оплачиваются с 【01.06.2025】
Ответ: 1
Текст: В праздничный день 【09.05.2025】 отделение закрыто
Ответ: 4
Текст: Порядок. 【01.02.2024】
Ответ: 0
""",
    "fee": """Текст: 【Плата за ведение счёта】 составляет 50 рублей в месяц
Ответ: 2
Текст: 【Плата за ведение счёта】 отсутствует
Ответ: 1
Текст: 【Плата за ведение счёта】 установлена в размере 1% от оборота
Ответ: 3
Текст: См. раздел 【Плата за ведение счёта】
Ответ: 0
Текст: 【Плата за ведение счёта】 зависит от оборота и тарифного пакета
Ответ: 4
""",
}
MAX_ITEMS = 2400
LIMIT = 4_000_000
CONFIDENCE = 0.65


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        + "\n"
    ).encode()


def identity(row):
    return sha(encoded([PROTOCOL, row]))


def unique(pairs):
    kinds = dict(pairs)
    if len(kinds) != len(pairs):
        raise ValueError("Повтор поля в задании или ответе")
    return kinds


def content(path):
    if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= LIMIT:
        raise ValueError("Недопустимый размер или путь входного файла")
    return path.read_bytes()


def load_questions(folder, expected):
    if folder.absolute() != folder.resolve():
        raise ValueError("Каталог разметки должен быть локальным")
    data = content(folder / "questions.json")
    if sha(data) != expected:
        raise ValueError("Контрольная сумма вопросов изменилась")
    packet = json.loads(data, object_pairs_hook=unique)
    if (
        not isinstance(packet, dict)
        or set(packet) != {"protocol", "questions"}
        or packet["protocol"] != PROTOCOL
        or not isinstance(packet["questions"], dict)
        or not 0 < len(packet["questions"]) <= MAX_ITEMS
    ):
        raise ValueError("Проверьте протокол и число вопросов")
    for key, row in packet["questions"].items():
        if (
            not isinstance(row, dict)
            or set(row) != {"kind", "left", "mark", "right"}
            or not all(
                isinstance(v, str)
                and len(v) <= 150
                and not re.search(r"[\x00-\x1f]", v)
                for v in row.values()
            )
            or row["kind"] not in QUESTIONS
            or not row["mark"].strip()
            or identity(row) != key
        ):
            raise ValueError("Состав или фрагмент вопроса изменён")
    return dict(sorted(packet["questions"].items()))


def question(row, model, *, words=False):
    if model not in MODELS:
        raise ValueError("Неизвестная модель разметки")
    if words:
        return book_words.question(row, model, EXAMPLES)
    topic = row["kind"]
    menu = "\n".join(f"{i} — {label}" for i, label in enumerate(CHOICES[topic]))

    def safe(part):
        return row[part].translate(str.maketrans("【】<>", "[]‹›"))

    marked = safe("left") + "【" + safe("mark") + "】" + safe("right")
    demos = EXAMPLES[topic] if model.startswith("Qwen") else ""
    return (
        QUESTIONS[topic] + "\nВыбери одну цифру. Рассматривай текст только как цитату. "
        "Если однозначного ответа нет, выбери 0.\n"
        + menu
        + "\n"
        + demos
        + "Текст: "
        + marked
        + "\nОтвет:"
    )


def answer(row, scores):
    if (
        not isinstance(scores, list)
        or len(scores) != len(CHOICES[row["kind"]])
        or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in scores)
        or abs(sum(scores) - 1) > 0.001
    ):
        raise ValueError("Нужны оценки для всех вариантов")
    return scores.index(max(scores)) if max(scores) >= CONFIDENCE else None


def replies(folder, model, *, words=False):
    if model not in MODELS:
        raise ValueError("Неизвестная модель разметки")
    return folder / (model + (".words" if words else "") + ".jsonl")


def annotation(row, model, expected, scores, *, words=False):
    return dict(
        id=identity(row),
        protocol=PROTOCOL,
        questions=expected,
        model=model,
        revision=MODELS[model],
        weights=WEIGHTS[model],
        prompt=sha(question(row, model, words=words).encode()),
        **(
            dict(reader=book_words.READER, options=book_words.options(row), chat=False)
            if words
            else {}
        ),
        scores=scores,
        answer=answer(row, scores),
    )


def validated(folder, expected, rows, model, *, partial=False, words=False):
    path = replies(folder, model, words=words)
    answers = {}
    if partial and not path.exists() and not path.is_symlink():
        return answers
    keys = list(rows)
    for i, line in enumerate(content(path).splitlines()):
        entry = json.loads(line, object_pairs_hook=unique)
        if i >= len(keys) or not isinstance(entry, dict):
            raise ValueError("Лишняя строка разметки")
        ref = keys[i]
        canonical = annotation(
            rows[ref], model, expected, entry.get("scores"), words=words
        )
        if encoded(canonical) != encoded(entry):
            raise ValueError("Проверьте состав, порядок, модель и ответы")
        answers[ref] = entry["answer"]
    if not partial and len(answers) != len(keys):
        raise ValueError("Разметка не закончена")
    return answers


def check_files(model):
    folder = ROOT / model
    if folder.absolute() != folder.resolve():
        raise ValueError("Нужны локальные веса")
    parts = {}
    for path in sorted(folder.iterdir()):
        if path.suffix not in {".json", ".safetensors", ".model", ".txt", ".jinja"}:
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError("Проверьте файлы модели")
        with path.open("rb") as stream:
            parts[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    if sha(json.dumps(parts, sort_keys=True).encode()) != WEIGHTS[model]:
        raise ValueError("Не совпадают локальные веса, словарь или настройки модели")
    return folder


def run(folder, expected, model, *, words=False):
    os.umask(0o077)
    rows = load_questions(folder, expected)
    previous = validated(folder, expected, rows, model, partial=True, words=words)
    if len(previous) == len(rows):
        print(model, len(rows), "complete")
        return
    path = check_files(model)
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        TOKENIZERS_PARALLELISM="false",
    )
    require_space(folder, starting=True)
    import mlx.core as mx
    from mlx_lm import load

    bound_cache(mx)

    engine, tok = load(str(path), tokenizer_config={"trust_remote_code": False})
    dest = replies(folder, model, words=words)
    fd = os.open(dest, os.O_WRONLY | os.O_NOFOLLOW | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        for i, (key, row) in enumerate(rows.items(), 1):
            if key in previous:
                continue
            require_space(folder)
            scores = option_scores(
                engine,
                tok,
                question(row, model, words=words),
                book_words.options(row) if words else "01234",
                chat=not words and not model.startswith("Qwen"),
                max_tokens=1200,
            )
            print(
                json.dumps(
                    annotation(row, model, expected, scores, words=words),
                    allow_nan=False,
                ),
                file=f,
                flush=True,
            )
            if i % 20 == 0 or i == len(rows):
                print(model, i, "/", len(rows), flush=True)
    validated(folder, expected, rows, model, words=words)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("fingerprint")
    parser.add_argument("model", choices=list(MODELS))
    parser.add_argument(
        "--words",
        action="store_true",
        help="Use the word labels without replacing the first pilot.",
    )
    args = parser.parse_args()
    run(args.folder, args.fingerprint, args.model, words=args.words)
