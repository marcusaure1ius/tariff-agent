"""Optimistic limits for issued forms. No answers, model outputs or quality scores."""

import json
import re
from collections import Counter
from dataclasses import dataclass, field

from qa import quality

PRODUCT = {
    "rko": "РКО",
    "savings": "Накопительные счета",
    "deposit": "Срочные депозиты",
    "overnight": "Овернайт",
    "tax": "Налоговые копилки",
}
METRIC = {
    "numbers": ("Числа", "terms"),
    "mapping": ("Привязка условий", "terms"),
    "extraction": ("Извлечение", "terms"),
    "changes": ("Изменения", "pair"),
    "news_precision": ("Точность новостей", "news"),
    "news_recall": ("Полнота новостей", "news"),
}


def require(ok):
    if not ok:
        raise ValueError("Не удалось сверить структуру формы и ссылки на редакции")


def original_ids(kind, path, rows):
    # Only the first citation is visible in the form. One question can cover
    # many editions, so count the union of all its published references.
    from qa.expert_index import unique

    filename, section = {
        "ubrr": ("sources.json", "sources"),
        "vtb": ("evidence.json", "refs"),
    }[kind]
    sibling = path.with_name(filename)
    require(
        sibling.resolve() == sibling
        and sibling.is_file()
        and 0 < sibling.stat().st_size <= 128 * 1024**2
    )
    book = json.loads(sibling.read_bytes(), object_pairs_hook=unique)
    require(isinstance(book, dict) and book.get("eligible") is False)
    documents = book.get("documents")
    references = book.get(section)
    require(isinstance(documents, dict) and isinstance(references, dict))
    seen = set()
    for row in rows:
        refs = references.get(row["id"])
        require(
            type(row.get("occurrences")) is int
            and isinstance(refs, list)
            and len(refs) == row["occurrences"] > 0
        )
        related = set()
        for ref in refs:
            require(isinstance(ref, dict))
            digest = ref.get("document")
            require(
                isinstance(digest, str)
                and re.fullmatch(r"[0-9a-f]{64}", digest)
                and digest in documents
            )
            related.add(digest)
        require(
            row.get("document") == refs[0]["document"]
            and type(row.get("files")) is int
            and row["files"] == len(related)
        )
        seen.update(related)
    return seen


def pair_bound(data):
    documents = {item["id"] for item in data["documents"]}
    edges = set()
    used = set()
    for pair in data["pairs"]:
        a, b = pair.get("left"), pair.get("right")
        require(isinstance(a, str) and isinstance(b, str))
        require(a != b and a in documents and b in documents)
        edges.add(frozenset((a, b)))
        used.update((a, b))
    # Even if an expert later discards some edges, two independent pairs
    # cannot have an endpoint in common. A component count could understate
    # this bound if a connecting edge is discarded.
    return min(len(edges), len(used) // 2)


@dataclass
class Capacity:
    documents: set = field(default_factory=set, repr=False)
    by_bank: dict = field(default_factory=dict, repr=False)
    counts: Counter = field(default_factory=Counter)

    def observe(self, kind, path, data):
        if kind in ("first", "topics"):
            self.counts["news"] += len(data["articles"])
        elif kind in ("ubrr", "vtb"):
            docs = original_ids(kind, path, data["passages"])
            self.by_bank.setdefault(kind, set()).update(docs)
            self.documents.update(docs)
        elif kind == "bspb":
            # An operation name or fee category cannot establish a numeric
            # amount, coverage of changes or the applicable period.
            self.counts["single_cells"] += len(data["passages"])
        elif kind == "rates":
            self.counts["rates"] += len(data["cards"])
        elif kind == "terms":
            self.counts["agreements"] += len(data["documents"])
            self.counts["pairs"] += len(data["pairs"])
            self.counts["independent_pairs"] += pair_bound(data)
        else:
            raise ValueError("Неизвестная группа форм")

    def report(self):
        # The blind WB packets do not assign products. Count every original
        # in favour of each product separately, never add the two bounds.
        totals = self.counts
        wb = totals["agreements"] + totals["rates"]
        limits = {
            k: quality.Bucket().report(v)["minimum"] for k, v in quality.LIMITS.items()
        }
        rows = {}
        for product in quality.PRODUCTS:
            potential = dict(terms=0, pair=0, news=totals["news"])
            if product == "rko":
                potential["terms"] = len(self.documents)
            if product in ("deposit", "overnight"):
                potential.update(terms=wb, pair=totals["independent_pairs"])
            rows[product] = {}
            for name, minimum in limits.items():
                ceiling = potential[METRIC[name][1]]
                rows[product][name] = dict(
                    ceiling=ceiling,
                    minimum=minimum,
                    missing_at_least=max(0, minimum - ceiling),
                )
        return dict(
            eligible=False,
            inputs=dict(
                publications=totals["news"],
                **(
                    dict(single_cells=totals["single_cells"])
                    if totals["single_cells"]
                    else {}
                ),
                ubrr=len(self.by_bank.get("ubrr", ())),
                vtb=len(self.by_bank.get("vtb", ())),
                rko=len(self.documents),
                rates=totals["rates"],
                agreements=totals["agreements"],
                pairs=totals["pairs"],
                pair_limit=totals["independent_pairs"],
            ),
            products=rows,
        )


def render(info):
    counts = info["inputs"]
    sections = []
    gaps = sum(
        row["missing_at_least"] > 0
        for metrics in info["products"].values()
        for row in metrics.values()
    )
    total = sum(len(metrics) for metrics in info["products"].values())
    for product, metrics in info["products"].items():
        rows = []
        for name, result in metrics.items():
            short = result["missing_at_least"]
            note = f"от {short}" if short else "неизвестно"
            rows.append(
                f'<tr><th scope="row">{METRIC[name][0]}</th>'
                f"<td>{result['minimum']}</td><td>{result['ceiling']}</td>"
                f'<td class="{"short" if short else "unknown"}">{note}</td></tr>'
            )
        sections.append(
            f"<table><caption>{PRODUCT[product]}</caption>"
            '<thead><tr><th scope="col">Метрика</th><th scope="col">Нужно</th>'
            '<th scope="col">До</th><th scope="col">Нехватка</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
    return f"""<details class="capacity">
<summary>Хватит ли этих материалов для приёмки?</summary>
<p><b>Для {gaps} из {total} проверок данных точно не хватит.</b>
Остальные сможем оценить после разметки и объединения связанных примеров.</p>
<p>«Нужно» — минимум по методике приёмки. «До» — сколько независимых групп можно получить из этих форм в лучшем случае. Нехватку по строкам складывать нельзя. Один документ может повлиять на несколько показателей.</p>
{"".join(sections)}
<h2>Как мы считали</h2>
{("<p>В отдельной форме Банка «Санкт-Петербург» проверяем вид операции и способ расчёта комиссии. Эти карточки не увеличивают число проверок точных цен и дат.</p>" if counts.get("single_cells") else "")}
<p>В карточках УБРиР и ВТБ есть ссылки на {counts["rko"]} разных редакций документов (УБРиР — {counts["ubrr"]}, ВТБ — {counts["vtb"]}). Если одно условие встречается в нескольких файлах, учитываем каждый из них один раз.</p>
<p>По ВБ Банку у нас до {counts["rates"]} документов со ставками и до {counts["agreements"]} договоров. Для депозитов и овернайта отдельно допускаем, что подойдут все материалы банка. Складывать эти оценки нельзя.</p>
<p>Изменения проверяем по парам редакций, которые уже есть в формах. У ВБ Банка таких пар {counts["pairs"]}. Без общих документов можно взять не более {counts["pair_limit"]}.</p>
<p>Каждая из {counts["publications"]} публикаций может касаться любого направления. Сколько разных событий попадёт в расчёт точности и полноты, станет известно после разметки и сравнения с результатом агента.</p>
<p>Мы учли только материалы из форм ниже. Ответы экспертов и моделей здесь не используются. Допуск к выпуску рассчитывается отдельно.</p></details>"""
