"""Independent topic labels for a frozen intake frame. No Radar inference imports."""

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .fetch import MODELS, ROOT
else:
    from fetch import MODELS, ROOT

PRODUCTS = ("rko", "savings", "deposit", "overnight", "tax")
LABELS = ("РКО", "Накопительный счёт", "Депозит", "Овернайт", "Налоговая копилка")
OPTIONS = "012345"
MENU = """Выбери номер наиболее точной темы по содержанию заголовка. Совпадения названия банка недостаточно. Если ни одна тема не подходит, выбери 0. Дай только одну цифру.
0 — прочее
1 — расчётно-кассовое обслуживание, банковские пакеты РКО, платежи и комиссии
2 — накопительные счета, процент на остаток
3 — срочные банковские вклады и депозиты
4 — овернайт, автоматическое размещение на ночь
5 — резерв на налоги и налоговая копилка
"""
DEMOS = """Сообщение: Стоимость РКО снизилась на сто рублей
Тема: 1
Сообщение: Открыт новый парк
Тема: 0
Сообщение: На банковский вклад на год начислят больше процентов
Тема: 3
Сообщение: Банк предлагает ипотеку
Тема: 0
Сообщение: Новый сервис будет откладывать деньги на налоги
Тема: 5
Сообщение: Выросла ставка по накопительному счёту
Тема: 2
Сообщение: Банк изменил время приёма овернайтов
Тема: 4
Сообщение: ИП будет проще подать налоговую декларацию
Тема: 0
"""

PROTOCOL = "press-topic-v3"
THRESHOLD = 0.60


def sha(data):
    return hashlib.sha256(data).hexdigest()


def question(value, model):
    # Keep the untrusted story in a single line. This is a fixed classification,
    # with no tools, executable content or follow-up generation.
    plain = " ".join(value.split())
    samples = DEMOS if model.startswith("Qwen") else ""
    return MENU + samples + "Сообщение: " + plain + "\nТема:"


def parse(scores):
    # Six categories. Multiple themes and near ties go to the expert.
    if (
        not isinstance(scores, list)
        or len(scores) != len(OPTIONS)
        or any(type(x) not in (float, int) or not 0 <= x <= 1 for x in scores)
        or abs(sum(scores) - 1) > 0.001
    ):
        return None
    if max(scores) < THRESHOLD:
        return "?????"
    topic = scores.index(max(scores))
    return "".join("1" if i == topic else "0" for i in range(1, 6))


def classify(engine, tok, text, model):
    import mlx.core as mx

    ids = []
    for option in OPTIONS:
        (token,) = tok.encode(option, add_special_tokens=False)
        if tok.decode([token]) != option:
            raise ValueError("Категория не представлена одним токеном")
        ids.append(token)
    chat = question(text, model)
    if not model.startswith("Qwen"):
        chat = tok.apply_chat_template(
            [dict(role="user", content=chat)],
            tokenize=False,
            enable_thinking=False,
            add_generation_prompt=True,
        )
    ids_in = tok.encode(
        chat,
        add_special_tokens=tok.bos_token is None or not chat.startswith(tok.bos_token),
    )
    logits = engine(mx.array([ids_in]))[0, -1, :]
    values = mx.softmax(logits[mx.array(ids)].astype(mx.float32))
    return values.tolist()


def verify_sources(folder, expected):
    """Verify all listing bytes, including those with no selected stories."""
    raw = (folder / "listings.json").read_bytes()
    if sha(raw) != expected:
        raise ValueError("Изменились источники")
    data = json.loads(raw)
    design = (folder / "design.json").read_bytes()
    plan = json.loads(design)

    def spec(item):
        return item["bank"], item["kind"], item["url"]

    if (
        sha(design) != data["design"]
        or plan["split"] != "intake"
        or plan["method"] != 1
        or plan["window"] != 24
        or Counter(map(spec, plan["all"])) != Counter(map(spec, data["results"]))
    ):
        raise ValueError("Изменился план отбора")
    sources = set()
    for item in data["results"]:
        if item["status"] == "error":
            continue
        digest = item["digest"]
        if (
            item["status"] != "ok"
            or not re.fullmatch("[a-f0-9]{64}", digest)
            or sha((folder / "listings" / digest).read_bytes()) != digest
        ):
            raise ValueError("Изменилась исходная страница")
        sources.add((digest, item["bank"], item["kind"], item["at"][:10]))
    return sources


def frame(folder, expected):
    raw = (folder / "frame.json").read_bytes()
    if not re.fullmatch("[a-f0-9]{64}", expected) or sha(raw) != expected:
        raise ValueError("Изменилась выборка")
    state = json.loads(raw)
    if (
        state["split"] != "intake"
        or state["eligible"] is not False
        or not state["items"]
    ):
        raise ValueError("Нужен отдельный снимок входных материалов")
    sources = verify_sources(folder, state["listings"])
    used = set()
    clusters = set()
    rows = {}
    for item in state["items"]:
        digest = item["digest"]
        key = item["id"]
        parts = urlsplit(item["url"])
        if (
            not re.fullmatch("[a-f0-9]{64}", digest)
            or key != "press-" + digest
            or key in rows
            or (item["source"], item["bank"], item["kind"], item["observed"])
            not in sources
            or type(item["position"]) is not int
            or not 1 <= item["position"] <= 24
            or item["url"] in used
            or item["cluster"] in clusters
            or re.search(r"[\s\x00-\x1f\\]", item["url"])
            or parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError("Неверный ключ карточки")
        blob = (folder / "originals" / digest).read_bytes()
        if sha(blob) != digest or not blob.strip():
            raise ValueError("Изменилась карточка")
        used.add(item["url"])
        clusters.add(item["cluster"])
        rows[key] = dict(item, text=blob.decode("utf-8"))
    return rows


def annotation(row, model, expected, raw):
    return dict(
        id=row["id"],
        frame=expected,
        model=model,
        revision=MODELS[model],
        protocol=PROTOCOL,
        input=sha(question(row["text"], model).encode()),
        answer=parse(raw),
        raw=raw,
    )


def validated(folder, expected, rows, model, *, complete=True):
    path = folder / (model + ".jsonl")
    if not complete and not path.exists():
        return {}
    result = {}
    for line in path.read_text().splitlines():
        entry = json.loads(line)
        key = entry["id"]
        if (
            key not in rows
            or key in result
            or entry != annotation(rows[key], model, expected, entry["raw"])
        ):
            raise ValueError("Изменился вопрос, версия модели либо состав ответов")
        result[key] = entry["answer"]
    if complete and set(result) != set(rows):
        raise ValueError("Разметка не закончена")
    return result


def run(folder, expected, model):
    os.umask(0o077)
    rows = frame(folder, expected)
    previous = validated(folder, expected, rows, model, complete=False)
    if len(previous) == len(rows):
        print(model, len(rows), "complete")
        return
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        TOKENIZERS_PARALLELISM="false",
    )
    from mlx_lm import load

    engine, tok = load(str(ROOT / model), tokenizer_config={"trust_remote_code": False})
    with (folder / (model + ".jsonl")).open("a", encoding="utf-8") as out:
        for n, (key, row) in enumerate(rows.items(), 1):
            if key in previous:
                continue
            raw = classify(engine, tok, row["text"], model)
            entry = annotation(row, model, expected, raw)
            print(json.dumps(entry, ensure_ascii=False), file=out, flush=True)
            if n % 25 == 0 or n == len(rows):
                print(model, n, "/", len(rows), flush=True)
    validated(folder, expected, rows, model)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("fingerprint")
    p.add_argument("model", choices=list(MODELS))
    args = p.parse_args()
    run(args.folder, args.fingerprint, args.model)
