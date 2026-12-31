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


def test_reconstruct_known_addresses_only_against_deployed_roster():
    before = {"a": [dict(url="https://one.ru", kind="terms")]}
    after = {"a": [*before["a"], dict(url="https://two.ru", kind="page")]}
    record = dict(key="a", attempts=[dict(url="https://one.ru", state="ok")])
    manifests = [dict(build="old", profiles=before), dict(build="new", profiles=after)]
    results = ops.coverage([[record], [record]], manifests)
    assert [(r["total"], r["read"], r["missing"]) for r in results] == [
        (1, 1, 0),
        (2, 1, 1),
    ]
    with pytest.raises(ValueError):
        ops.coverage([[record]], [])
    record["measured"] = ops.roster.measure(after["a"], record)
    with pytest.raises(ValueError):
        ops.coverage([[record]], manifests)
    assert ops.coverage([[record]], [])[0]["total"] == 2


def test_versioned_registry_manifest_includes_own_rss_and_territories():
    from qa.monitoring_snapshot import manifest

    region = dict(
        url="https://qa.example.org/rates",
        name="Пример",
        kind="terms",
        bank="sample",
        region="Казань",
    )
    rss = dict(
        url="https://qa.example.org/news",
        name="Новости примера",
        kind="rss",
        bank="rss",
    )
    profiles = manifest(dict(sources=[region, rss]), "123456789abc")["profiles"]
    assert profiles["sample"][0]["region"] == "Казань"
    assert profiles["Новости примера"] == [dict(url=rss["url"], kind="rss")]
    with pytest.raises(ValueError):
        manifest({}, "release-unsafe")


def sample_run(version, values):
    rows = []
    attempts = []
    for area, kind, status in values:
        item = dict(url="https://bank.example.org/fees", kind=kind, region=area)
        rows.append(item)
        attempts.append({**item, "state": status})
    check = dict(key="a", attempts=attempts)
    check["measured"] = ops.roster.measure(rows, check)
    return [check], dict(build=version, profiles={"a": rows})


def test_compare_registered_sources_preserves_failures_and_separates_new_coverage():
    runs, manifests = zip(
        sample_run(
            "one",
            [
                ("Москва", "file", "error"),
                ("Казань", "page", "ok"),
                ("Псков", "page", "deferred"),
                ("Пермь", "page", "ok"),
            ],
        ),
        sample_run(
            "two",
            [
                ("Москва", "file", "error"),
                ("Казань", "page", "error"),
                ("Псков", "page", "ok"),
                ("Пермь", "terms", "ok"),
                ("Самара", "terms", "ok"),
            ],
        ),
        sample_run(
            "three",
            [
                ("Москва", "file", "parse_error"),
                ("Казань", "page", "error"),
                ("Псков", "page", "ok"),
                ("Самара", "terms", "ok"),
            ],
        ),
    )
    r = ops.same_registry(runs, manifests)
    assert r["total"] == 3 and r["alwaysRead"] == 0
    assert r["alwaysFailed"] == r["neverRead"] == 1
    assert r["improved"] == r["regressed"] == 1
    assert [x["common"]["read"] for x in r["runs"]] == [1, 1, 1]
    assert [x["other"]["read"] for x in r["runs"]] == [1, 2, 1]
    assert r["runs"][0]["common"]["attempted"] == 2
    assert "https://" not in str(r) and "Москва" not in str(r)
    with pytest.raises(ValueError):
        ops.same_registry(runs, manifests[:-1])
    with pytest.raises(ValueError):
        ops.same_registry(runs, manifests[::-1])
    runs[1][0]["measured"] = None
    with pytest.raises(ValueError):
        ops.same_registry(runs, manifests)
