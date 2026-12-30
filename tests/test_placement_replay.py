"""Offline checks never read a real account or qualify as stage receipts."""

import os
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_bspb_rules import materials
from test_placements import NOW, dataset
from test_placements import request as compare

from app import config, placement_terms, placements, store
from qa import editions
from qa import placement_replay as lab


def test_all_original_examples_are_excluded_from_independent_evaluation(
    monkeypatch, tmp_path
):
    assert len(lab.manifest()) == 22
    removed = lab.manifest()[0]["sha256"]
    remaining = lab.release.known_editions() - {removed}
    monkeypatch.setattr(lab.release, "known_editions", lambda: remaining)
    with pytest.raises(ValueError, match="исключения"):
        lab.manifest()
    path = tmp_path / "bad.json"
    path.write_bytes(b"[]")
    monkeypatch.setattr(lab, "MANIFEST", path)
    with pytest.raises(ValueError, match="контрольный"):
        lab.manifest()


def test_source_changed_or_missing_fails_before_replay(tmp_path):
    with pytest.raises(editions.MissingInput):
        list(lab.inputs(tmp_path))
    (tmp_path / lab.manifest()[0]["sha256"]).write_bytes(b"html")
    with pytest.raises(editions.MissingInput, match="изменилось"):
        list(lab.inputs(tmp_path))


def test_replay_uses_a_disposable_local_store_and_a_new_account(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "invalid")
    monkeypatch.setenv("POLZA_API_KEY", "unused")
    monkeypatch.setattr(
        config, "read_env", lambda: pytest.fail("developer environment")
    )
    root = store.ROOT
    used = []

    def seed(rows):
        assert "DATABASE_URL" not in os.environ and "POLZA_API_KEY" not in os.environ
        assert (
            os.environ["RADAR_HOST"] == "testserver"
            and os.environ["RADAR_WORKER"] == "external"
        )
        assert root != store.ROOT and store.ROOT.is_dir()
        used.append(store.ROOT)
        store.initialize()
        return {"illustration": {}}

    def local(client, checks, **kw):
        assert placements.datetime.now(store.TZ) == lab.AT
        response = client.post(
            "/api/placements/compare",
            json=dict(
                banks=["bspb"],
                scenario=dict(
                    product="tax", start="2026-12-29", amount=0, days=1, share=6
                ),
            ),
        )
        assert response.status_code == 200 and not response.json()["rows"]
        assert kw == dict(delo=True, extended=True, balances=True)
        return 0

    monkeypatch.setattr(lab, "seed", seed)
    monkeypatch.setattr(lab.placement_reference, "validate", local)
    monkeypatch.setattr(lab, "boundary", lambda *_: None)
    result = lab.run(tmp_path)
    assert not result["eligible"] and result["scope"] == "offline"
    assert not used[0].exists() and store.ROOT == root
    assert os.environ["DATABASE_URL"] == "invalid"
    assert not list(Path(tmp_path).iterdir())


def test_stale_registry_explains_a_historical_gap(monkeypatch):
    appendix, full, registry, grid = materials()
    registry.attempt["at"] = (NOW - timedelta(days=1)).isoformat()
    monkeypatch.setattr(
        placements,
        "identify",
        lambda _, now: placement_terms.extract(
            [appendix, full, registry, grid], now=now
        ),
    )
    day = date(2026, 10, 19)
    params = compare(
        product="tax",
        amount=0,
        share=6,
        start=day,
        days=33,
        flows=[dict(day=day, kind="sales", amount=2000000)],
    )
    params = placements.Comparison(banks=["bspb"], scenario=params.scenario)
    result = placements.comparison(dataset("bspb"), params, NOW)
    assert not result["rows"] and not result["compared"]
    assert "с реестром банка" in result["gaps"][0]["reason"]
    registry.attempt["at"] = NOW.isoformat()
    result = placements.comparison(dataset("bspb"), params, NOW)
    assert "нет применимой редакции" in result["gaps"][0]["reason"]
    assert not result["rows"]
