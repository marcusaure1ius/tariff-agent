import json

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


def test_scope_deduplicates_addresses_but_preserves_channel_operations():
    url = "https://demo.example/terms"
    state = {
        "sources": [
            dict(bank="demo", kind="page", url=url, region="Казань", segment=audience)
            for audience in ("ИП", "ЮЛ")
        ]
    }
    check = {
        "attempts": [
            dict(
                url=url + "?utm_campaign=1",
                region="Казань",
                segment="ИП",
                state="ok",
                channel="tariffs",
            ),
            dict(url=url, region="Казань", segment="ИП", state="error", channel="news"),
            dict(url=url, region="Москва", segment="ИП", state="ok", channel="tariffs"),
            dict(
                url=url + "#part1",
                region="Москва",
                segment="ИП",
                state="parse_error",
                channel="tariffs",
            ),
            dict(
                url=url + "?product=1",
                region="Казань",
                segment="ИП",
                state="deferred",
                channel="tariffs",
            ),
            dict(
                url=url, region="Казань", segment="", state="error", channel="tariffs"
            ),
        ]
    }
    split = roster.breakdown(state, "demo", check)
    assert split["roster"] == roster.coverage(state, "demo", check)
    assert split["roster"]["read"] == 1 and split["roster"]["missing"] == 1
    assert split["linkScope"] == dict(
        registered=[0, 1],
        missing=[dict(url=url, kind="page", region="Казань", segment="ЮЛ")],
        additional=dict(total=3, attempted=2, read=0, errors=2, deferred=1, missing=0),
    )
    saved = dict(check, **split)
    assert roster.error_origins(saved, "tariffs", 2)["errorOrigins"] == dict(
        registered=0, additional=2
    )
    assert roster.error_origins(saved, "news", 1)["errorOrigins"] == dict(
        registered=1, additional=0
    )
    assert not roster.error_origins(saved, "tariffs", 3)
    assert not roster.error_origins(check, "tariffs", 2)


def test_old_scope_requires_original_registry_and_counts_and_is_not_written_back():
    url = "https://demo.example/terms"
    source = dict(bank="demo", kind="page", url=url)
    check = dict(
        attempts=[dict(url=url, state="ok"), dict(url=url + "/1", state="error")]
    )
    state = dict(sources=[source], checks=dict(demo=check))
    check["roster"] = roster.coverage(state, "demo", check)
    display = roster.display_checks(state)["demo"]
    assert display["linkScope"]["registered"] == [0]
    assert display["linkScope"]["additional"]["errors"] == 1
    assert "linkScope" not in check
    state["sources"][0] = dict(source, kind="terms")
    assert "linkScope" not in roster.display_checks(state)["demo"]
    state["sources"][0] = source
    check["roster"] = dict(check["roster"], read=0)
    assert "linkScope" not in roster.display_checks(state)["demo"]
    state["checks"]["demo"] = display
    state["sources"].append(dict(source, url=url + "/1"))
    assert roster.display_checks(state)["demo"]["linkScope"]["registered"] == [0]


def test_latest_source_history_and_panel_agree_on_additional_failure():
    from app import desk, main, observations

    store.initialize()
    bank = "sber"
    planned = roster.inventory({}, bank)
    extra = "https://demo.example/discount.pdf"
    attempts = [
        dict(url=item["url"], state="ok", kind=item["kind"]) for item in planned
    ]
    attempts.append(dict(url=extra, state="error", kind="file", reason="HTTP 404"))
    market.save_check(bank, dict(count=0, attempts=attempts, failed=[extra], logs=[]))
    check = json.loads(main.read_state(view="sources").body)["checks"][bank]
    stored = main.check_history(bank)[0]
    assert check["linkScope"] == stored["linkScope"]
    assert check["linkScope"]["registered"] == list(range(len(planned)))
    summary = main.check_history(bank, True)[0]
    assert "linkScope" not in summary and "revision" not in summary["roster"]
    assert summary["roster"]["total"] == summary["roster"]["read"] == len(planned)
    assert summary["roster"]["errors"] == 0
    assert summary["additional"]["errors"] == summary["errors"] == 1
    now = observations.instant(check["date"])
    state = store.load()
    panel = desk.channel(state, [bank], "tariffs", now)
    assert panel["rows"][0]["errorOrigins"] == dict(registered=0, additional=1)
    assert "errorOrigins" not in desk.channel(state, [bank], "news", now)["rows"][0]
    row = next(r for r in market.coverage(state) if r["bank"] == bank)
    assert (
        row["additional"] == summary["additional"]
        and row["roster"] == summary["roster"]
    )
