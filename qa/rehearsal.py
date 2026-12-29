"""Stage-only coverage and independent checks. Never creates an acceptance lock."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import httpx

from qa import quality, release
from qa.parallel import STAGE
from qa.placement_reference import validate

PRODUCT = {
    "rko": "РКО",
    "savings": "Накопительные счета",
    "deposit": "Срочные депозиты",
    "overnight": "Овернайт",
    "tax": "Налоговые копилки",
}
METRICS = {
    "numbers": "Верные числа и единицы",
    "mapping": "Верные автоматические сопоставления",
    "extraction": "Найденные условия",
    "changes": "Найденные изменения",
    "news_precision": "Точность Market Watch",
    "news_recall": "Полнота Market Watch",
}
REGIONS = {"Москва", "Новосибирск", "Санкт-Петербург"}


def is_control(row):
    return (
        row.get("bank"),
        row.get("cell"),
        row.get("plan"),
        row.get("service"),
        row.get("segment"),
    ) == ("bspb", "F31", "Деловой.Мобильный", "person", "ЮЛ")


def rko_checks(history, dec, jan):
    """Validate a published date transition independently of the tariff parser."""

    def rows(source):
        return [v for v in source if is_control(v)]

    def steps(source):
        return [(row["region"], row["amount"], row["unit"]) for row in rows(source)]

    events = rows(history)
    result = {
        "Три региональные редакции": REGIONS <= {e["region"] for e in events},
        "Без задвоения события": len(
            [
                e
                for e in events
                if e.get("start") == "2027-01-01" and e["region"] in REGIONS
            ]
        )
        == len(REGIONS),
        "Дельта по исходной ячейке F31": all(
            any(
                e["region"] == region
                and (e.get("before"), e["amount"], e.get("unit"), e.get("start"))
                == (1.8, 1.9, "%", "2027-01-01")
                for e in events
            )
            for region in REGIONS
        ),
        "Подтверждённые строки с доказательством": all(
            r.get("approved") and r.get("proof")
            for subset in (dec, jan)
            for r in rows(subset)
            if r["region"] in REGIONS
        ),
    }
    for label, values, rate in (
        ("31 декабря 2026", dec, 1.8),
        ("1 января 2027", jan, 1.9),
    ):
        amounts = steps(values)
        for region in sorted(REGIONS):
            result[f"{label} · {region}"] = [
                a[1:] for a in amounts if a[0] == region
            ] == [(rate, "%")]
    return result


def coverage(public, news, checks):
    pairs = public["items"]
    banks = {v["bank"] for v in pairs}
    if (
        len(banks) != 20
        or len(pairs) != 100
        or {(v["bank"], v["product"]) for v in pairs}
        != {(b, p) for b in banks for p in PRODUCT}
    ):
        raise ValueError("Карта 20 × 5 неполна или содержит повтор")
    selected = [
        n
        for n in news
        if n.get("topic") in {"market", "tariff", "product"} and not n.get("duplicate")
    ]
    groups = {}
    for product in PRODUCT:
        sample = [v for v in pairs if v["product"] == product]
        links = {
            (v["bank"], s["url"], s.get("region", ""), s.get("segment", "")): s
            for v in sample
            for s in v["sources"]
        }
        results = checks.get(product, [])
        groups[product] = dict(
            banks=len(sample),
            comparable=sum(bool(v["comparable"]) for v in sample),
            complete=sum(bool(v["complete"]) for v in sample),
            sourced=sum(bool(v["sources"]) for v in sample),
            status=dict(Counter(row["status"] for row in sample)),
            links=len(links),
            read=sum(
                s["state"] == "ok" and not s.get("deferredAt") for s in links.values()
            ),
            errors=sum(s["state"] in {"error", "parse_error"} for s in links.values()),
            news=sum(product in n.get("directions", []) for n in selected),
            checks=len(results),
            failures=[x["case"] for x in results if x["outcome"] != "pass"],
        )
    return dict(
        asOf=public["asOf"],
        directions=groups,
        news=len(news),
        selected=len(selected),
        shared=sum(not n.get("directions") for n in selected),
        explained=sum(bool(n.get("reason")) for n in selected),
        undated=sum(bool(n.get("undated")) for n in selected),
        byTopic=dict(Counter(n.get("topic", "unknown") for n in news)),
    )


def collect(client, revision):
    def get(uri):
        return client.get("/api/" + uri).raise_for_status().json()

    def exact_build():
        b = get("build")
        if b["commit"] != revision[:12] or not b["test"]:
            raise ValueError("Нужен изолированный тест на этой сборке")
        return b

    build = exact_build()
    user, secret = Path(".local/test-stage/access.txt").read_text().splitlines()[:2]
    client.post(
        "/api/login", json=dict(username=user, password=secret)
    ).raise_for_status()
    checks = {}
    try:
        seen = validate(client, checks)
        rko = rko_checks(
            get("changes?bank=bspb"),
            get("tariffs?as_of=2026-12-31"),
            get("tariffs?as_of=2027-01-01"),
        )
        checks["rko"] = [
            dict(case=k, outcome="pass" if v else "fail") for k, v in rko.items()
        ]
        info = coverage(get("placements"), get("news"), checks)
        exact_build()
    finally:
        client.post("/api/logout").raise_for_status()
    return dict(
        **info,
        build=build["commit"],
        revision=revision,
        stage=STAGE,
        originals=seen,
        checks=checks,
    )


def render(data):
    groups = data["directions"]
    count = sum(v["checks"] for v in groups.values())
    failures = [f"{PRODUCT[k]} · {x}" for k, v in groups.items() for x in v["failures"]]
    lines = [
        "# Тарифный радар · проверка на тестовом контуре",
        "",
        f"Сборка [\x60{data['build']}\x60](https://github.com/marcusaure1ius/tariff-agent/commit/{data['revision']}) · [открыть стенд]({STAGE}/#savings) · {data['asOf']}",
        "",
        "**Перенос в прод заблокирован.** Эта сводка проверяет известные примеры и покрытие. Допуск требует независимой оценки по закрытой выборке и личного подтверждения владельца.",
        "",
        f"Пройдено {count - len(failures)} из {count} регрессионных сверок. Проверены контрольные суммы {data['originals']} исходных PDF. В РКО проверяется изменение в ячейке F31 для одного пакета в трёх регионах на стыке 2026 и 2027 годов.",
        "",
        *["- " + issue for issue in failures],
        "",
        "| Направление | Банки с прямой ссылкой из 20 | Можно сравнить | Прочитано адресов | Ошибки | Сигналы | Сверки |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, row in groups.items():
        lines.append(
            f"| {PRODUCT[key]} | {row['sourced']} | {row['comparable']} | {row['read']} / {row['links']} | {row['errors']} | {row['news']} | {row['checks'] - len(row['failures'])} / {row['checks']} |"
        )
    lines += [
        "",
        "Прямой адрес может быть недоступен или содержать только рекламное описание. Число сопоставимых банков относится к условиям на дату проверки. Условия, применимые только в другом сценарии, не гарантируют подходящего предложения в конкретном расчёте. Общие адреса могут входить в несколько строк.",
        "",
        "## Market Watch",
        "",
        f"В архиве {data['news']} публикаций. В ленте {data['selected']} сигналов без повторов, из них {data['explained']} с объяснением, {data['undated']} без установленной даты. У {data['shared']} нет однозначной привязки к одному из пяти продуктов. Новость может затрагивать несколько направлений. Сигналы не меняют ставки.",
        "",
        "## Независимая приёмка",
        "",
        "Требования применяются к каждому направлению отдельно. По объёму считаются независимые наблюдения с поправкой на общие редакции. Число отзывов моделей и количество строк документа не заменяют этот объём.",
        "",
        "| Показатель | Порог | Минимум на направление |",
        "| --- | ---: | ---: |",
        *[
            f"| {METRICS[name]} | {value}% | {quality.Bucket().report(value)['minimum']} |"
            for name, value in quality.LIMITS.items()
        ],
        "",
        "Обязательны отсутствие критических ошибок, совпадение версии всех протоколов и успешная проверка изолированного восстановления. Итоговый автоматический допуск выдаёт только отдельная команда qa.release.",
        "",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("revision")
    args = ap.parse_args()
    rev = args.revision
    if (
        not __debug__
        or not re.fullmatch("[a-f0-9]{40}", rev)
        or rev != release.git("rev-parse", "HEAD")
        or release.git("status", "--porcelain")
    ):
        raise ValueError("Для отчёта необходим чистый коммит и полный SHA")
    folder = Path(".local/reports", rev)
    folder.mkdir(parents=True, exist_ok=True)
    with httpx.Client(
        base_url=STAGE, headers={"x-tariff": "local"}, timeout=75, trust_env=False
    ) as client:
        data = collect(client, rev)
    if rev != release.git("rev-parse", "HEAD") or release.git("status", "--porcelain"):
        raise ValueError("Сборка изменилась во время сверки")
    (folder / "rehearsal.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2)
    )
    (folder / "rehearsal.md").write_text(render(data))
    for k, v in data["directions"].items():
        print(k, v["sourced"], v["comparable"], v["checks"], v["failures"])
    print(data["selected"], data["explained"], "Market Watch")
    if any(v["failures"] for v in data["directions"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
