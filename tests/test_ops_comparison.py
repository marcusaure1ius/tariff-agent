import pytest

from qa import compare_ops as ops


def one(k, ok, failed, skipped=0):
    def url(key):
        return "https://example.org/" + key

    return dict(
        key=k,
        urls=list(map(url, ok + failed)),
        failed=list(map(url, failed)),
        count=len(ok),
        skipped=skipped,
    )


def test_distinguish_shared_addresses_from_expanding_roster():
    base = [one("a", "aab", "cd", 20)]
    runs = [[one("a", "acx", "bd", 7), one("b", "d", "a")], [one("a", "dc", "be")]]
    report = ops.compare(base, runs)
    assert report["baseline"]["distinct"] == 4
    a = report["runs"][0]
    assert a["sameCohort"]["banks"] == 1 and a["full"]["banks"] == 2
    assert a["common"] == dict(
        count=4,
        retained=1,
        recovered=1,
        regressions=1,
        failedBoth=1,
        previousOnly=0,
        currentOnly=1,
    )
    assert report["commonToAll"] == dict(count=3, errors=[2, 2, 1])
    assert "https://" not in str(report)


def test_refuse_incomplete_or_double_run():
    with pytest.raises(ValueError):
        ops.compare([one("a", "a", "")], [[one("b", "a", "")]])
    with pytest.raises(ValueError):
        ops.compare([one("a", "a", "")] * 2, [[one("a", "a", "")]])
    with pytest.raises(ValueError):
        ops.export(
            dict(
                jobs=[
                    dict(
                        keys=["a"],
                        target="all",
                        started="2026-12-01",
                        finished="2026-12-02",
                    )
                ],
                check_history=[],
            ),
            "2026-12-01",
        )
