"""The shared desk lists observed website revisions with no personal read state."""

import json
from datetime import datetime, timedelta

import pytest

from app import inbox, main, store

URL = "https://www.tbank.ru/business/tariffs/"


def entry(i):
    key = f"{i:032x}"
    return dict(
        id="site:" + key,
        event=key,
        previous="f" * 32,
        date=(
            datetime.fromisoformat("2026-12-14T14:00:00+03:00") + timedelta(minutes=i)
        ).isoformat(),
        kind="site.revised",
        scope="system",
        bank="tbank",
        url=URL,
        region="Омск",
        segment="ИП",
        body="30 ₽ → 40 ₽",
        title=f"Изменение {i}",
        readAt=123,
        internal="Служебное поле",
    )


def test_preview_and_archive_agree_on_clock_deduplication_and_private_fields():
    store.initialize()
    # History may arrive late. Sort by actual observation time, including offset.
    batch = [entry(i) for i in range(130)]
    batch.extend([entry(129), dict(entry(131), date="2026-12-14T12:00:00+07:00")])
    with store.LOCK:
        state = store.load()
        state.update(notifications=batch)
        store.commit(state)
    preview = main.state(compact=True)
    full = main.state(compact=False)
    response = main.read_state(view="sites")
    archive = json.loads(response.body)
    assert archive.keys() == {"siteChanges", "siteTotal"}
    assert response.headers["Cache-Control"] == "private, no-store"
    assert preview["siteTotal"] == archive["siteTotal"] == 131
    assert len(archive["siteChanges"]) == 100
    assert [x["title"] for x in preview["siteChanges"]] == [
        f"Изменение {n}" for n in (129, 128, 127)
    ]
    assert archive["siteChanges"][:3] == preview["siteChanges"]
    assert full["siteChanges"] == archive["siteChanges"] == inbox.common()
    assert not (full["history"] or preview["history"])
    for item in archive["siteChanges"]:
        assert "readAt" not in item and "internal" not in item
        assert item["scope"] == "Омск · ИП"
        assert "doc" not in item and "rate" not in item


@pytest.mark.parametrize(
    "diff",
    [
        {"scope": "team"},
        {"scope": "private"},
        {"scope": None},
        {"kind": "document.revised"},
        {"kind": "task"},
        {"kind": "tariff.anomaly"},
        {"date": "n/a"},
        {"event": "unknown"},
        {"previous": "not-a-page"},
        {"previous": "1".rjust(32, "0")},
        {"bank": "sber"},
        {"url": URL + "?utm_source=person"},
        {"url": "https://example.org/not-public"},
        {"url": "https://www.tbank.ru/business/unknown"},
        {"id": "site:another"},
        {"body": ""},
        {"title": None},
    ],
)
def test_shared_history_skips_unregistered_or_non_public_entries(diff):
    assert inbox.site_changes(dict(notifications=[dict(entry(1), **diff)])) == dict(
        siteChanges=[], siteTotal=0
    )


def test_sites_view_does_not_load_digests_pricing_or_personal_tasks(monkeypatch):
    def read(*collections):
        assert collections == ("notifications",)
        return dict(notifications=[entry(1)])

    monkeypatch.setattr(store.LOCK, "read", read)
    payload = json.loads(main.read_state(view="sites").body)
    assert payload["siteTotal"] == 1 and payload["siteChanges"][0]["url"] == URL
