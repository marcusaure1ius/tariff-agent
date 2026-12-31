import json

import pytest

from qa import quality, readiness, release

REV = "a" * 40


def sample():
    return {
        "revision": REV,
        "build": REV[:12],
        "stage": readiness.STAGE,
        "asOf": "2026-12-30T08:13:00+03:00",
        "news": 321,
        "selected": 18,
        "explained": 17,
        "directions": {
            p: dict(
                banks=20,
                sourced=10,
                comparable=3,
                complete=2,
                status={"ok": 5, "private-source": 15},
                links=16,
                read=5,
                errors=8,
                news=4,
                checks=2,
                failures=["private-case"],
            )
            for p in quality.PRODUCTS
        },
        "checks": {
            p: [
                dict(case="good", outcome="pass"),
                dict(case="private-case", outcome="fail"),
            ]
            for p in quality.PRODUCTS
        },
    }


def test_same_revision_counts_only(tmp_path):
    (tmp_path / "rehearsal.json").write_text(json.dumps(sample()))
    panel = readiness.panel(tmp_path, REV)
    assert panel["limits"]["numbers"] == {"minimum": 299, "threshold": 99}
    cov = panel["coverage"]
    assert cov["at"] == "2026-12-30T08:13:00+03:00"
    assert cov["selected"] == 18 and cov["explained"] == 17
    assert set(cov["rows"]) == set(quality.PRODUCTS)
    assert cov["rows"]["tax"]["passed"] == 1
    assert "private-" not in json.dumps(panel)
    assert readiness.panel(tmp_path, REV[:12] + "b" * 28)["coverage"] == {
        "state": "invalid"
    }
    with pytest.raises(ValueError):
        readiness.panel(tmp_path, REV[:12])


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(stage="elsewhere"),
        lambda d: d.update(asOf="2026-12-30"),
        lambda d: d.update(build="x" * 12),
        lambda d: d.update(explained=200),
        lambda d: d["directions"].pop("deposit"),
        lambda d: d["checks"]["savings"].pop(),
        lambda d: d["directions"]["tax"].update(status={"error": 19}),
        lambda d: d["directions"]["overnight"].update(read=11),
        lambda d: d["directions"]["rko"].update(failures=[]),
        lambda d: d["directions"]["rko"].update(comparable=True),
        lambda d: d["directions"]["rko"].update(comparable=11),
        lambda d: d["directions"]["tax"].update(links=-1),
    ],
)
def test_reject_inconsistent_or_mixed_coverage(tmp_path, change):
    d = sample()
    change(d)
    path = tmp_path / "rehearsal.json"
    path.write_text(json.dumps(d))
    assert readiness.coverage(tmp_path, REV) == {"state": "invalid"}


def test_do_not_show_results_without_current_independent_run(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "ROOT", tmp_path)
    lock = tmp_path / "qa" / "acceptance.lock.json"
    lock.parent.mkdir()
    lock.write_text(json.dumps({"method": 1, "sha256": None}))
    report = tmp_path / "release.json"
    report.write_text('{"eligible":true}')
    assert readiness.independent(tmp_path, REV) == {"state": "unsealed"}
    lock.write_text(json.dumps({"method": 1, "sha256": "0" * 64}))
    assert readiness.independent(tmp_path, REV) == {"state": "absent"}
    (tmp_path / "acceptance.json").write_text("{}")

    def failed(*args):
        raise ValueError("private-path")

    monkeypatch.setattr(release, "assess", failed)
    assert readiness.independent(tmp_path, REV) == {"state": "invalid"}
    item = quality.Bucket()
    item.add("private-document", 49, 50)
    result = dict(
        revision=REV,
        dataset="0" * 64,
        excluded=["private-case"],
        metrics={
            p: {k: item.report(v) for k, v in quality.LIMITS.items()}
            for p in quality.PRODUCTS
        },
    )
    monkeypatch.setattr(release, "assess", lambda folder, revision: result)
    safe = readiness.independent(tmp_path, REV)
    assert safe["state"] == "measured"
    assert "private-" not in json.dumps(safe)
    assert safe["rows"]["tax"]["numbers"] == dict(
        ratio=0.98, total=50, clusters=1, effective=1, deficit=298, passed=False
    )
    result["dataset"] = "f" * 64
    assert readiness.independent(tmp_path, REV) == {"state": "invalid"}
