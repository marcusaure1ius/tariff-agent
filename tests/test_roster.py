from app import cadence, market, roster, store


def test_only_direct_registered_scoped_checks_count():
    link = "https://demo.example/terms"
    other = "https://demo.example/deposits"
    state = {
        "sources": [
            {
                "bank": "demo",
                "name": "Банк",
                "url": url,
                "kind": "page",
                "region": region,
            }
            for url, region in [
                (link, "Москва"),
                (link, "Казань"),
                (other, ""),
                (other, "Сочи"),
            ]
        ]
    }
    check = {
        "attempts": [
            dict(url=link + "?utm_source=press", region="Казань", state="ok"),
            dict(url=link, region="Казань", state="ok"),
            dict(url=link, region="Москва", state="ok"),
            dict(url=link, region="Москва", state="parse_error"),
            dict(url=other, state="deferred"),
            dict(url=other + "/attachment", state="ok"),
        ]
    }
    counts = roster.coverage(state, "demo", check)
    assert counts["total"] == 4
    assert counts["attempted"] == 2 and counts["read"] == 1
    assert counts["errors"] == counts["deferred"] == counts["missing"] == 1
    assert counts == roster.coverage(state, "demo", check)
    assert roster.coverage(state, "demo", {})["missing"] == 4
    assert not roster.combined([counts, None])
    assert not roster.combined([])
    state["sources"].pop()
    assert roster.coverage(state, "demo", check)["revision"] != counts["revision"]


def test_counts_frozen_per_check_and_visible_only_after_run():
    store.initialize()
    name, url = next(iter(roster.feeds({}).items()))
    market.save_check(name, dict(count=0, logs=[[url, "Нет публикаций"]], failed=[]))
    bank = "alfa"
    market.save_check(
        bank,
        dict(
            count=0,
            logs=[],
            failed=[],
            attempts=[
                dict(
                    url=roster.inventory({}, bank)[0]["url"], state="error", kind="page"
                )
            ],
        ),
    )
    s = store.load()
    items = {x["key"]: {"roster": x["roster"]} for x in s["check_history"]}
    assert items[name]["roster"]["read"] == 1
    job = {
        "id": "id",
        "status": "running",
        "keys": [name, bank],
        "results": items,
        "done": [name],
    }
    assert cadence.describe(job, s["schedule"], None)["roster"] is None
    job.update(status="partial", done=[name, bank])
    summary = cadence.describe(job, s["schedule"], None)["roster"]
    assert summary["read"] == 1 and summary["errors"] == 1
    assert (
        summary["total"]
        == summary["missing"] + 2
        == 1 + len(roster.inventory({}, bank))
    )
