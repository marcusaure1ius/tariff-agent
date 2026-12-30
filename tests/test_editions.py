"""Frozen inputs must not smuggle the correct response, borrow a date or lose a row."""

import hashlib
import json
from datetime import date
from io import BytesIO

import openpyxl
import pytest

from app import sources
from qa import candidate, editions, quality, release, replay_originals

DAY = date(2026, 12, 29)
CATALOG = "https://www.bspb.ru/business/settlement-service/tariffs"
URL = "https://s3.ru-msk.k2.cloud/bucket-cms-prod/tariff.xlsx"


def blob(root, data):
    sha = hashlib.sha256(data).hexdigest()
    (root / sha).write_bytes(data)
    return sha


def sheet(root):
    book = openpyxl.Workbook()
    table = book.active
    table.title = "Контроль"
    table["A1"] = "Действует с 01.01.2027"
    table["A4"] = "Ведение счёта 550 руб."
    target = BytesIO()
    book.save(target)
    return blob(root, target.getvalue())


def source(root):
    listing = f'<p>Тарифы</p><a href="{URL}">Тарифы Москва</a><a href="{URL}">Тарифы Новосибирск</a>'.encode()
    parent = quality.Related(
        url=CATALOG, digest=blob(root, listing), format="html", observed=DAY
    )
    return quality.Source(
        url=URL,
        parent=parent,
        format="document",
        digest=sheet(root),
        locator="*",
        observed=DAY,
        region="",
        segment="",
    )


def observation(ref, bank="bspb", product="rko", kind="terms"):
    return quality.Observation(
        id="new", bank=bank, product=product, kind=kind, materials=[ref]
    )


def test_xlsx_through_full_blinded_process_including_parent_links(tmp_path):
    ref = source(tmp_path)
    obs = observation(ref)
    result = candidate.infer(obs, tmp_path)
    assert len(result.facts) == 2
    assert {f.region for f in result.facts} == {"Москва", "Новосибирск"}
    for f in result.facts:
        assert f.anchor == "Контроль · строка 4" and f.number == 550 and not f.auto
    payload = dict(
        dataset="a" * 64, nonce="b" * 64, inputs=[obs.model_dump(mode="json")]
    )
    external = release.execute(payload, tmp_path)
    assert quality.Result.model_validate(external["results"]["new"]) == result
    different = ref.parent.model_copy(update={"url": "https://example.org/other"})
    other = ref.model_copy(update={"parent": different})
    assert [x.region for x in candidate.infer(observation(other), tmp_path).facts] == [
        ""
    ]


def test_rejects_changed_missing_and_redirected_inputs(tmp_path):
    ref = source(tmp_path)
    path = tmp_path / ref.digest
    obs = observation(ref)
    valid = path.read_bytes()
    path.write_bytes(b"changed")
    with pytest.raises(editions.MissingInput):
        candidate.infer(obs, tmp_path)
    path.unlink()
    with pytest.raises(editions.MissingInput):
        candidate.infer(obs, tmp_path)
    path.write_bytes(valid)
    parent = tmp_path / ref.parent.digest
    link = parent.rename(tmp_path / "other")
    parent.symlink_to(link)
    with pytest.raises(editions.MissingInput):
        candidate.infer(obs, tmp_path)
    with pytest.raises(editions.MissingInput):
        editions.original(tmp_path, "../other")
    invalid = ref.model_copy(
        update={"digest": blob(tmp_path, b"bogus"), "parent": None}
    )
    assert not candidate.infer(observation(invalid), tmp_path).facts


def test_frozen_dates_are_checked_and_release_rejects_excerpts(tmp_path):
    ref = source(tmp_path)
    p = ref.parent
    for diff in (
        dict(text="Уже одобрено"),
        dict(locator="Фрагмент"),
        dict(region="Москва"),
        dict(parent=p.model_copy(update={"observed": date(2027, 1, 1)})),
        dict(parent=p.model_copy(update={"digest": ref.digest})),
        dict(parent=p.model_copy(update={"format": "document"})),
        dict(related=[p]),
    ):
        with pytest.raises(ValueError):
            quality.Source.model_validate({**ref.model_dump(), **diff})
    short = ref.model_copy(
        update=dict(parent=None, format="excerpt", text="Ведение счёта 100 руб.")
    )
    with pytest.raises(ValueError, match="оригиналы"):
        release.execute(
            {"inputs": [observation(short).model_dump(mode="json")]}, tmp_path
        )


def test_blind_html_and_news_are_processed_by_their_own_channels(tmp_path):
    rows = "<table><caption>Тарифы предпринимателей в рублях</caption><tr><td>Тарифы на обслуживание расчётного счёта для компаний, обслуживающихся по программе «Тест»</td></tr><tr><td>Ведение счёта 680 руб.</td></tr></table>"
    ref = quality.Source(
        url=CATALOG,
        digest=blob(tmp_path, rows.encode()),
        format="html",
        locator="*",
        observed=DAY,
        region="",
        segment="",
    )
    assert any(
        f.number == 680 and f.anchor == "Таблица 1"
        for f in candidate.infer(observation(ref), tmp_path).facts
    )
    with pytest.raises(ValueError):
        observation(ref, kind="news")
    text = "Изменения в тарифах для бизнеса\nМеняется комиссия за обслуживание счёта ИП"
    news = ref.model_copy(
        update={
            "url": "https://www.sberbank.ru/news/business/101",
            "format": "publication",
            "digest": blob(tmp_path, text.encode()),
        }
    )
    with pytest.raises(ValueError):
        observation(news, "sber", "deposit")
    out = candidate.infer(observation(news, "sber", kind="news"), tmp_path)
    assert out.relevant and not out.facts and not out.changes
    assert not candidate.infer(
        observation(news, "sber", "tax", "news"), tmp_path
    ).relevant


def test_related_originals_are_checked_even_if_product_has_no_parser(tmp_path):
    ref = source(tmp_path)
    page = ref.parent.model_copy(update={"url": "https://example.org/other"})
    combo = ref.model_copy(update={"parent": None, "related": [page]})
    (tmp_path / page.digest).unlink()
    with pytest.raises(editions.MissingInput):
        candidate.infer(observation(combo, "sber", "deposit"), tmp_path)
    blocked = ref.model_copy(
        update={"url": next(iter(sources.PLACEMENT_FILES["bspb"])), "parent": None}
    )
    assert not candidate.infer(observation(blocked), tmp_path).facts


def test_denied_changes_do_not_create_publishable_price_movements():
    old = quality.Fact(
        anchor="R7",
        number=120,
        unit="₽",
        service="monthly",
        plan="Пакет",
        region="Москва",
        segment="ЮЛ",
        start=DAY,
        end=None,
        condition="",
        auto=True,
    )
    new = old.model_copy(update=dict(number=130, start=date(2027, 1, 1)))
    assert [e.effective for e in editions.compare([old], [new])] == [new.start]
    for bad in (
        {"number": 120},
        {"start": None},
        {"start": date(2025, 1, 1)},
        {"auto": False},
        {"unit": "%"},
        {"region": "Казань"},
    ):
        assert not list(editions.compare([old], [new.model_copy(update=bad)]))
    assert not list(editions.compare([old, old], [new]))
    assert not list(editions.compare([old], [new, new]))


def test_training_index_excludes_parent_even_if_forgotten_in_locked_labels(tmp_path):
    ref = source(tmp_path)
    row = observation(ref)
    case = quality.Case(
        observation=row,
        expected=quality.Result(),
        cluster="one",
        stratum="sheet",
        models=["first", "second"],
        agreement=True,
        expert_review="signed",
    )
    manifest = quality.Corpus(
        version=1,
        split="acceptance",
        evidence="real",
        frozen_by="expert",
        excluded={},
        tuning_digests=[],
        cases=[case],
    )
    raw = manifest.model_dump_json().encode()
    assert len(release.known_editions()) >= 18
    with pytest.raises(ValueError, match="проверочного набора"):
        quality.run(
            raw,
            hashlib.sha256(raw).hexdigest(),
            "1" * 40,
            lambda _: pytest.fail("training data"),
            {},
            excluded_editions={ref.parent.digest},
        )
    with pytest.raises(ValueError, match="при настройке"):
        quality.Corpus.model_validate(
            {**manifest.model_dump(), "tuning_digests": [ref.parent.digest]}
        )


def test_rehearsal_is_never_a_score_or_a_way_to_pass_acceptance(tmp_path):
    folder = tmp_path / "sandbox"
    directory = folder / "originals"
    directory.mkdir(parents=True)
    data = observation(source(directory)).model_dump(mode="json")
    question = folder / "observations.json"
    question.write_text(json.dumps(dict(split="tuning", observations=[data])))
    report = replay_originals.inspect(folder)
    assert not report["eligible"] and report["products"]["rko"]["values"] == 2
    assert len(report["tuning_digests"]) == 2
    question.write_text(json.dumps(dict(split="acceptance", observations=[data])))
    with pytest.raises(ValueError):
        replay_originals.inspect(folder)


def test_verified_rule_change_requires_contiguous_dates_and_unique_stable_cell():
    a = quality.Fact(
        anchor="Лист 1 · E13",
        number=99,
        unit="₽/платёж",
        service="payment",
        plan="Основной",
        region="Москва",
        segment="Все",
        start=date(2026, 12, 1),
        end=date(2026, 12, 28),
        condition="Первое условие",
        auto=True,
    )
    b = a.model_copy(update=dict(start=DAY, end=None, condition="С исключением"))
    assert len(list(editions.compare([a], [b], clauses=True))) == 1
    assert not list(editions.compare([a], [b]))
    for bad in (
        dict(condition=a.condition),
        dict(anchor="Лист 2 · E13"),
        dict(start=date(2026, 12, 27)),
        dict(start=date(2026, 12, 30)),
        dict(auto=False),
        dict(start=None),
        dict(condition=""),
        dict(region="Сочи"),
    ):
        assert not list(editions.compare([a], [b.model_copy(update=bad)], clauses=True))
    assert not list(editions.compare([a, a], [b], clauses=True))
    assert not list(editions.compare([a], [b, b], clauses=True))
