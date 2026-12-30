"""Release metrics for a blinded, frozen corpus. This is not a production deployer."""

import hashlib
import json
import math
import secrets
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PRODUCTS = ("rko", "savings", "deposit", "overnight", "tax")
LIMITS = {
    "numbers": 99,
    "mapping": 98,
    "extraction": 95,
    "changes": 95,
    "news_precision": 90,
    "news_recall": 90,
}
SUITES = {
    "unit",
    "integration",
    "regression",
    "db_restore",
    "collector_rollback",
    "runtime_load",
    "github_actions",
    "agent",
}
CRITICAL = {
    "early_effect",
    "news_as_rate",
    "wrong_unit",
    "wrong_product",
    "wrong_region",
    "revoked_access",
}
for product in PRODUCTS:
    SUITES.update(
        {f"{product}.{key}" for key in ("playwright", "browser_use", "calculations")}
    )

Key = Annotated[str, Field(min_length=1, max_length=300)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Build = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]


class Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )


class Fact(Strict):
    anchor: Key
    number: Decimal = Field(max_digits=30, decimal_places=12)
    unit: Key
    service: Key
    plan: str
    region: str
    segment: str
    start: date | None
    end: date | None
    condition: str
    auto: bool = Field(strict=True, default=False)

    def mapping(self):
        return (
            self.anchor,
            self.service,
            self.plan,
            self.region,
            self.segment,
            self.start,
            self.end,
            self.condition,
        )

    def amount(self):
        return (self.anchor, self.number, self.unit)


class Change(Strict):
    before: Fact | None
    after: Fact | None
    effective: date | None

    def identity(self):
        def key(fact):
            return (fact.amount(), fact.mapping()) if fact else None

        return (key(self.before), key(self.after), self.effective)

    @model_validator(mode="after")
    def different(self):
        a, b, _ = self.identity()
        if a == b:
            raise ValueError("Нет изменения")
        return self


class Result(Strict):
    facts: list[Fact] = Field(default_factory=list)
    changes: list[Change] = Field(default_factory=list)
    relevant: bool | None = Field(strict=True, default=None)

    def check_kind(self, kind):
        if (
            ((kind == "news") != (self.relevant is not None))
            or (self.facts and kind != "terms")
            or (self.changes and kind != "pair")
        ):
            raise ValueError("Ответ не соответствует типу испытания")


Address = Annotated[str, Field(pattern=r"^https://[^\s]+$", max_length=4096)]


class Related(Strict):
    """A companion document observed by the cutoff, such as a rate appendix."""

    url: Address
    digest: Digest
    observed: date
    format: Literal["document", "html"]


class Source(Strict):
    url: Address
    digest: Digest
    text: str = ""
    locator: Key
    observed: date
    region: str
    segment: str
    format: Literal["excerpt", "document", "html", "publication"] = "excerpt"
    related: list[Related] = Field(default_factory=list, max_length=12)
    parent: Related | None = None

    def files(self):
        yield self
        if self.parent:
            yield self.parent
        yield from self.related

    @model_validator(mode="after")
    def immutable(self):
        if self.format == "excerpt":
            if not self.text or self.related or self.parent:
                raise ValueError("Фрагменту нужен текст без внешних приложений")
            return self
        if self.text or self.locator != "*" or self.region or self.segment:
            raise ValueError("Для полной редакции используйте оригинал целиком")
        if self.format == "publication" and (self.related or self.parent):
            raise ValueError("Новость не может дополнять тарифный сборник")
        unique = {self.digest}
        addresses = {self.url}
        if self.parent and (self.format != "document" or self.parent.format != "html"):
            raise ValueError("К файлу нужна исходная страница со ссылкой")
        for r in list(self.files())[1:]:
            if r.observed > self.observed or r.digest in unique or r.url in addresses:
                raise ValueError(
                    "Приложение повторяется или получено после даты проверки"
                )
            unique.add(r.digest)
            addresses.add(r.url)
        return self


class Observation(Strict):
    id: Key
    bank: Key
    product: Literal["rko", "savings", "deposit", "overnight", "tax"]
    kind: Literal["terms", "pair", "news"]
    materials: list[Source] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def validate_size(self):
        if (self.kind == "pair") != (len(self.materials) == 2):
            raise ValueError("Неверное число редакций")
        for material in self.materials:
            if material.format != "excerpt" and (self.kind == "news") != (
                material.format == "publication"
            ):
                raise ValueError("Неверный тип материала")
            if self.product != "rko" and material.parent:
                raise ValueError("Передайте сопутствующие условия в приложениях")
            if self.product == "rko" and material.related:
                raise ValueError("Для РКО проверяйте отдельную редакцию")
        if len(self.materials) == 2:
            a, b = self.materials
            if (a.format == "excerpt") != (b.format == "excerpt"):
                raise ValueError("Сопоставляйте источники одного уровня")
            if a.digest == b.digest or a.observed > b.observed:
                raise ValueError("Неверная контрольная пара")
        return self


class Case(Strict):
    observation: Observation
    expected: Result
    cluster: Key
    stratum: Key
    models: list[Key] = Field(min_length=2)
    agreement: bool = Field(strict=True)
    expert_review: Key | None = None

    @model_validator(mode="after")
    def validate_label(self):
        self.expected.check_kind(self.observation.kind)
        if len(set(self.models)) < 2 or not self.agreement and not self.expert_review:
            raise ValueError("Независимая проверка разметки не завершена")
        return self


class Corpus(Strict):
    version: Literal[1]
    split: Literal["acceptance"]
    evidence: Literal["real"]
    frozen_by: Key
    excluded: dict[Key, Key]
    tuning_digests: list[Digest]
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def independent(self):
        taken = set(self.excluded)
        calibration = set(self.tuning_digests)
        clusters = {}
        units = set()
        audits = defaultdict(list)
        for case in self.cases:
            obs = case.observation
            if obs.id in taken:
                raise ValueError("Повтор случая или возврат исключённого")
            taken.add(obs.id)
            for src in (
                file for material in obs.materials for file in material.files()
            ):
                if src.digest in calibration:
                    raise ValueError("Редакция использована при настройке")
                if clusters.setdefault(src.digest, case.cluster) != case.cluster:
                    raise ValueError("Одна редакция в разных кластерах")
            identity = (
                obs.product,
                obs.kind,
                tuple(
                    (
                        tuple(sorted([s.digest, *(r.digest for r in s.related)])),
                        s.locator,
                    )
                    for s in obs.materials
                ),
            )
            if identity in units:
                raise ValueError("Повтор наблюдения")
            units.add(identity)
            if case.agreement:
                audits[obs.product].append(case)
        for rows in audits.values():
            if sum(bool(r.expert_review) for r in rows) < math.ceil(len(rows) * 0.20):
                raise ValueError("Выборочная проверка экспертом не завершена")
        return self


class Predictions(Strict):
    revision: Build
    nonce: Digest
    dataset: Digest
    results: dict[Key, Result]


class Evidence(Strict):
    revision: Build
    report: Digest
    outcome: Literal["pass", "fail", "skip"]


class Bucket:
    def __init__(self):
        self.hit = 0
        self.counts = Counter()

    def add(self, cluster, correct, total):
        if not 0 <= correct <= total:
            raise ValueError("Некорректный знаменатель")
        self.hit += correct
        if total:
            self.counts[cluster] += total

    def report(self, threshold):
        n = self.counts.total()
        needed = math.ceil(math.log(0.05) / math.log(threshold / 100))
        sum2 = sum(v * v for v in self.counts.values())
        effective = n * n / sum2 if n else 0
        ratio = self.hit / n if n else None
        interval = None
        if n:
            z = 1.95996398454
            center = ratio + z * z / (2 * effective)
            delta = z * math.sqrt(
                (ratio * (1 - ratio) + z * z / (4 * effective)) / effective
            )
            den = 1 + z * z / effective
            interval = [max(0, (center - delta) / den), min(1, (center + delta) / den)]
        return dict(
            passed=bool(
                n and n * n >= sum2 * needed and 100 * self.hit >= threshold * n
            ),
            correct=self.hit,
            errors=n - self.hit,
            total=n,
            clusters=len(self.counts),
            effective=effective,
            minimum=needed,
            deficit=max(0, needed - math.floor(effective)),
            ratio=ratio,
            threshold=threshold,
            interval95=interval,
        )


def matches(expected, predicted, key):
    counts = Counter(map(key, expected)) & Counter(map(key, predicted))
    return counts.total()


def tally(buckets, case, result):
    kind = case.observation.kind
    result.check_kind(kind)
    gold = case.expected

    def add(metric, hits, n):
        buckets[metric].add(case.cluster, hits, n)

    if kind == "news":
        hit = int(gold.relevant and result.relevant)
        add("news_precision", hit, int(result.relevant))
        add("news_recall", hit, int(gold.relevant))
    elif kind == "pair":
        add(
            "changes",
            matches(gold.changes, result.changes, Change.identity),
            len(gold.changes),
        )
    else:
        accepted = [i for i in result.facts if i.auto]
        add(
            "numbers", matches(gold.facts, result.facts, Fact.amount), len(result.facts)
        )
        add("mapping", matches(gold.facts, accepted, Fact.mapping), len(accepted))
        add(
            "extraction",
            matches(gold.facts, result.facts, lambda i: (i.mapping(), i.amount())),
            len(gold.facts),
        )


def evaluate(corpus, predicted, revision, nonce, dataset, evidence):
    if (predicted.revision, predicted.nonce, predicted.dataset) != (
        revision,
        nonce,
        dataset,
    ):
        raise ValueError("Подменены сборка, запуск или эталон")
    if set(predicted.results) != {c.observation.id for c in corpus.cases}:
        raise ValueError("Ответы пропущены или добавлены посторонние")
    groups = {p: {k: Bucket() for k in LIMITS} for p in PRODUCTS}
    for case in corpus.cases:
        obs = case.observation
        tally(groups[obs.product], case, predicted.results[obs.id])
    metrics = {
        product: {name: bucket.report(LIMITS[name]) for name, bucket in group.items()}
        for product, group in groups.items()
    }
    issues = [
        f"{product}.{k}"
        for product, items in metrics.items()
        for k, v in items.items()
        if not v["passed"]
    ]
    suites = {key: Evidence.model_validate(v) for key, v in evidence.items()}
    for name in sorted(SUITES | CRITICAL | set(suites)):
        event = suites.get(name)
        if not event or event.revision != revision or event.outcome != "pass":
            issues.append(name)
    return dict(
        eligible=not issues,
        requires_owner_approval=True,
        revision=revision,
        run=nonce,
        dataset=dataset,
        metrics=metrics,
        excluded=corpus.excluded,
        checks={k: v.model_dump() for k, v in suites.items()},
        blockers=issues,
    )


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повтор ключа JSON")
        result[key] = value
    return result


def run(raw, locked_digest, revision, execute, evidence, *, excluded_editions=()):
    """Only the fresh candidate callback sees inputs. Stored predictions are never read."""
    digest = hashlib.sha256(raw).hexdigest()
    if digest != locked_digest:
        raise ValueError("Нет утверждённого снимка или он изменился")
    corpus = Corpus.model_validate(json.loads(raw, object_pairs_hook=unique))
    if excluded_editions and any(
        original.digest in excluded_editions
        for case in corpus.cases
        for src in case.observation.materials
        for original in src.files()
    ):
        raise ValueError("В приёмку попала редакция из проверочного набора")
    nonce = secrets.token_hex(32)
    payload = dict(
        nonce=nonce,
        dataset=digest,
        inputs=[c.observation.model_dump(mode="json") for c in corpus.cases],
    )
    result = Predictions.model_validate(execute(payload))
    return evaluate(corpus, result, revision, nonce, digest, evidence)
