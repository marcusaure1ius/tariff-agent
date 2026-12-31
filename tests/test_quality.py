import hashlib
import json
from datetime import date

import pytest

from qa import candidate, release
from qa import quality as q
from qa.labels import review, spans

SHA = "a" * 40
DIGEST = "f" * 64


def make_obs(name="a", product="rko", kind="terms"):
    def material(index):
        return q.Source(
            url="https://example.org/doc",
            digest=hashlib.sha256((name + str(index)).encode()).hexdigest(),
            text="Ведение счёта " + str(50 + index) + " руб.",
            locator="стр. 2",
            observed=date(2026, 10, 20 + index),
            region="Россия",
            segment="Все",
        )

    return q.Observation(
        id=name,
        bank="tochka",
        product=product,
        kind=kind,
        materials=[material(i) for i in range(2 if kind == "pair" else 1)],
    )


def fact(value=50):
    return q.Fact(
        anchor="стр. 2",
        number=value,
        unit="₽/мес.",
        region="Россия",
        segment="Все",
        plan="",
        service="monthly",
        start=None,
        end=None,
        condition="",
        auto=True,
    )


def case(name="a", product="rko", kind="terms"):
    value = {
        "terms": q.Result(facts=[fact()]),
        "news": q.Result(relevant=True),
        "pair": q.Result(
            changes=[q.Change(before=fact(), after=fact(51), effective=None)]
        ),
    }[kind]
    return q.Case(
        observation=make_obs(name, product, kind),
        expected=value,
        cluster=name,
        stratum="all",
        models=["m1", "m2"],
        agreement=True,
        expert_review="audit-1",
    )


def manifest(rows):
    return q.Corpus(
        version=1,
        split="acceptance",
        evidence="real",
        frozen_by="fixture",
        cases=rows,
        excluded={},
        tuning_digests=[],
    )


def test_quality_checks_effective_size_and_no_rounding():
    assert [q.Bucket().report(p)["minimum"] for p in q.LIMITS.values()] == [
        299,
        149,
        59,
        59,
        29,
        29,
    ]
    bucket = q.Bucket()
    assert not bucket.report(99)["passed"]
    bucket.add("same", 700, 700)
    row = bucket.report(99)
    assert row["effective"] == 1 and row["deficit"] == 298 and not row["passed"]
    near = q.Bucket()
    for i in range(999):
        near.add(i, int(i >= 10), 1)
    assert round(near.hit / 999, 2) == 0.99
    assert not near.report(99)["passed"]
    near.add(1000, 1, 1)
    assert near.report(99)["passed"]
    lo, hi = near.report(99)["interval95"]
    assert 0 < lo < 0.99 < hi < 1


def test_no_empty_or_unverified_or_repeated_acceptance_samples():
    row = case()
    single = manifest([row]).model_dump()
    bads = [
        {"cases": []},
        {"evidence": "synthetic"},
        {"split": "tuning"},
        {"cases": [row, row]},
        {"tuning_digests": [row.observation.materials[0].digest]},
        {"excluded": {"a": "bad"}},
    ]
    for patch in bads:
        with pytest.raises(ValueError):
            q.Corpus.model_validate(single | patch)
    for changes in [
        {"agreement": False, "expert_review": None},
        {"models": ["m1", "m1"]},
        {"models": []},
        {"expert_review": None},
    ]:
        with pytest.raises(ValueError):
            q.Corpus.model_validate(single | {"cases": [row.model_dump() | changes]})
    clone = case("b")
    clone.observation.materials = row.observation.materials
    with pytest.raises(ValueError, match="кластерах"):
        manifest([row, clone])
    with pytest.raises(ValueError, match="Повтор ключа"):
        json.loads('{"abc":true,"abc":false}', object_pairs_hook=q.unique)


def test_extra_wrong_amount_wrong_unit_and_missing_terms_never_improve_quality():
    buckets = {k: q.Bucket() for k in q.LIMITS}
    expected = case()
    other = fact().model_copy(update={"unit": "%"})
    q.tally(buckets, expected, q.Result(facts=[fact(), fact(), other]))
    assert buckets["numbers"].hit == 1 and buckets["numbers"].counts.total() == 3
    assert buckets["mapping"].hit == 1 and buckets["mapping"].counts.total() == 3
    assert buckets["extraction"].hit == 1
    q.tally(buckets, case("b"), q.Result())
    assert buckets["extraction"].counts.total() == 2
    q.tally(buckets, case("c", kind="news"), q.Result(relevant=False))
    assert (
        buckets["news_recall"].counts.total() == 1
        and not buckets["news_precision"].counts
    )
    q.tally(buckets, case("d", kind="pair"), q.Result(changes=[]))
    assert buckets["changes"].counts.total() == 1 and buckets["changes"].hit == 0


def test_run_is_blind_and_rejects_cached_response_wrong_build_and_missing_case():
    raw = manifest([case()]).model_dump_json().encode()
    digest = hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValueError, match="снимка"):
        q.run(raw, DIGEST, SHA, lambda _: pytest.fail("execute"), {})
    answers = {}

    def fresh(inputs):
        assert "expected" not in str(inputs) and "expert_review" not in str(inputs)
        answers.update(
            dataset=digest,
            nonce=inputs["nonce"],
            revision=SHA,
            results={"a": q.Result()},
        )
        return answers

    report = q.run(raw, digest, SHA, fresh, {})
    assert (
        not report["eligible"]
        and "rko.numbers" in report["blockers"]
        and "github_actions" in report["blockers"]
    )
    with pytest.raises(ValueError, match="Подменены"):
        q.run(raw, digest, SHA, lambda _: answers, {})
    for replace in ({"revision": "0" * 40}, {"dataset": "0" * 64}, {"results": {}}):
        with pytest.raises(ValueError):
            q.run(raw, digest, SHA, lambda data: fresh(data) | replace, {})


def test_candidate_cannot_reorder_answers_in_a_sealed_batch():
    corpus = manifest([case("c"), case("a")])
    pred = q.Predictions(
        revision=SHA,
        dataset=DIGEST,
        nonce=DIGEST,
        results={"a": q.Result(), "c": q.Result()},
    )
    with pytest.raises(ValueError, match="порядок"):
        q.evaluate(corpus, pred, SHA, DIGEST, DIGEST, {})


def test_all_products_pass_simulation_and_one_failure_is_sufficient():
    # In-memory regression only. Never exported or pinned as acceptance evidence.
    cases = []
    for p in q.PRODUCTS:
        for kind, n in (("terms", 299), ("pair", 59), ("news", 29)):
            cases.extend(case(f"{p}.{kind}.{i}", p, kind) for i in range(n))
    corpus = manifest(cases)
    predictions = q.Predictions(
        revision=SHA,
        dataset=DIGEST,
        nonce=DIGEST,
        results={v.observation.id: v.expected.model_copy(deep=True) for v in cases},
    )
    evidence = {
        suite: dict(revision=SHA, report=DIGEST, outcome="pass")
        for suite in q.CRITICAL | q.SUITES
    }

    def check():
        return q.evaluate(corpus, predictions, SHA, DIGEST, DIGEST, evidence)

    report = check()
    assert report["eligible"] and report["requires_owner_approval"]
    evidence["revoked_access"]["outcome"] = "fail"
    assert check()["blockers"] == ["revoked_access"]
    evidence["revoked_access"]["outcome"] = "pass"
    evidence["overnight.browser_use"]["revision"] = "0" * 40
    assert check()["blockers"] == ["overnight.browser_use"]
    evidence["overnight.browser_use"]["revision"] = SHA
    for i in range(3):
        predictions.results[f"tax.terms.{i}"] = q.Result(facts=[fact(99)])
    assert check()["blockers"] == ["tax.numbers"]
    del evidence["tax.playwright"]
    assert "tax.playwright" in check()["blockers"]


def test_candidate_uses_application_logic_for_current_input():
    assert candidate.infer(make_obs()).facts[0].number == 50
    assert candidate.infer(make_obs(kind="pair")).changes[0].after.number == 51
    news = make_obs(kind="news")
    news.materials[0].text = "События в сфере культуры"
    assert candidate.infer(news).relevant is False
    value = release.execute(
        {
            "dataset": DIGEST,
            "nonce": DIGEST,
            "inputs": [make_obs().model_dump(mode="json")],
        }
    )
    assert value["revision"] == release.git("rev-parse", "HEAD")
    assert value["results"]["a"]["facts"][0]["number"] == "50.0"


def test_review_draw_and_span_ambiguity():
    assert not spans.parse("13", "До 13,3% годовых")
    assert not spans.parse("1", "От 1 до 3 млн, ставка 1%")
    assert spans.parse("A", "До 13,3% годовых")["value"] == "13,3% годовых"
    assert spans.parse("Z", "Ставка неизвестна")["absent"]
    rows = [
        dict(id=str(i), product="rko", reason="agreement" if i < 10 else "no_evidence")
        for i in range(12)
    ]
    pick = review.select(rows, "fixed")
    assert pick == review.select(rows, "fixed") and len(pick) == 4 and rows[-1] in pick


def test_clock_is_a_single_span_and_never_turns_into_a_rate():
    assert spans.parse("A", "до 21:00 и с 08:30")["value"] == "21:00"
    assert spans.parse("B", "до 21:00 и с 08:30")["value"] == "08:30"
    assert spans.parse("21", "до 21:00") is None
    assert spans.parse("A", "от 10 тысяч рублей")["value"] == "10 тысяч рублей"


def test_news_is_not_relevant_to_all_products_or_a_tariff():
    for p in q.PRODUCTS:
        obs = make_obs(kind="news", product=p)
        obs.materials[
            0
        ].text = (
            "Банк запустил ИИ для подбора ставки по накопительному счету для физлиц"
        )
        result = candidate.infer(obs)
        assert result.relevant == (p == "savings")
        assert not result.facts and not result.changes


def test_candidate_uses_tax_grid_without_rko_or_cross_product_leakage():
    from app.source_map import PLACEMENTS

    obs = make_obs(product="tax", kind="pair")
    obs.bank = "bspb"
    for index, s in enumerate(obs.materials):
        s.url = PLACEMENTS["bspb"]["tax"]
        s.text = f"Процентные ставки на минимальный остаток по счету\nдо 100 000 ₽ Не начисляется 100 000 – 500 000 ₽ 1% годовых 500 000 – 2 000 000 ₽ {4 + index}% годовых от 2 000 000 ₽ Не начисляется"
    changes = candidate.infer(obs).changes
    assert len(changes) == 1
    assert changes[0].before.number == 4 and changes[0].after.number == 5
    assert changes[0].effective is None and not changes[0].after.auto
    obs.kind = "terms"
    obs.materials = obs.materials[:1]
    assert [f.number for f in candidate.infer(obs).facts] == [0, 1, 4, 0]
    obs.product = "deposit"
    assert not candidate.infer(obs).facts
    obs.product = "tax"
    obs.materials[0].text = "Ведение счёта 50 руб."
    assert not candidate.infer(obs).facts
    obs.materials[0].url = "https://example.org/news"
    assert not candidate.infer(obs).facts


def test_rehearsal_catches_cross_region_duplicate_and_premature_change():
    from qa.rehearsal import REGIONS, rko_checks

    jan = [
        dict(
            bank="bspb",
            plan="Деловой.Мобильный",
            segment="ЮЛ",
            cell="F31",
            service="person",
            amount=1.9,
            before=1.8,
            unit="%",
            region=r,
            approved=True,
            proof="ok",
            start="2027-01-01",
        )
        for r in REGIONS
    ]
    dec = [dict(x, amount=1.8) for x in jan]
    assert all(rko_checks(jan, dec, jan).values())
    assert not all(rko_checks(jan, jan, jan).values())
    assert not all(rko_checks(jan, dec, jan[:-1] + [jan[0]]).values())
    assert not all(rko_checks(jan + [jan[0]], dec, jan).values())
    assert not all(rko_checks(jan, dec, [dict(x, unit="₽") for x in jan]).values())


def test_rehearsal_separates_sources_from_quotes_and_shared_stories_from_coverage():
    from qa.rehearsal import coverage, render

    rows = [
        dict(
            product=p,
            bank=str(b),
            status="failed",
            sources=[dict(url="https://example.org", state="error")],
            complete=False,
            comparable=False,
        )
        for b in range(20)
        for p in q.PRODUCTS
    ]
    public = dict(items=rows, asOf="2026-12-29")
    data = coverage(
        public,
        [
            dict(topic="market"),
            dict(topic="market", duplicate=True),
            dict(topic="product", directions=["rko", "savings"]),
            dict(topic="ignore"),
        ],
        {},
    )
    assert data["news"] == 4 and data["selected"] == 2 and data["shared"] == 1
    assert (
        data["directions"]["rko"]["news"] == 1
        and data["directions"]["deposit"]["news"] == 0
    )
    assert all(
        v["sourced"] == 20 and v["comparable"] == 0 for v in data["directions"].values()
    )
    assert "заблокирован" in render(dict(data, build="test", revision=SHA, originals=0))
    rows[-1] = rows[0]
    with pytest.raises(ValueError):
        coverage(public, [], {})
