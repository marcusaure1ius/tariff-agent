"""The worker has a shared memory limit with its browser subprocesses."""

from types import SimpleNamespace

import httpx
import pytest

from app import browser

MIB = 1024**2
URL = "https://www.psbank.ru/test"


def route(*, navigation=True, parent=None, method="GET", url=URL):
    return SimpleNamespace(
        request=SimpleNamespace(
            url=url,
            method=method,
            headers={},
            is_navigation_request=lambda: navigation,
            frame=SimpleNamespace(parent_frame=parent),
        ),
        abort=lambda: "aborted",
        fulfill=lambda **kwargs: kwargs,
    )


def client(data, status=200):
    return httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(status, content=data))
    )


def test_limited_cgroup_accounts_for_renderer_but_not_reclaimable_cache(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(browser, "CGROUP", tmp_path)
    assert browser._driver_room() == browser.DRIVER_WINDOW
    cap = tmp_path / "memory.max"
    snapshot = tmp_path / "memory.stat"
    snapshot.write_text(
        f"anon {380 * MIB}\nfile {170 * MIB}\nshmem {20 * MIB}\nkernel {16 * MIB}\n"
    )
    cap.write_text("max\n")
    assert browser._driver_room() == browser.DRIVER_WINDOW
    cap.write_text(str(600 * MIB))
    assert browser._driver_room() == 5 * MIB
    cap.write_text(str(455 * MIB))
    assert browser._driver_room() == 0
    cap.write_text(str(2048 * MIB))
    assert browser._driver_room() == browser.DRIVER_WINDOW
    snapshot.write_text("metric invalid")
    assert browser._driver_room() == browser.DRIVER_WINDOW


@pytest.mark.parametrize(
    "magic", [b"%PDF-1.5\n", b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"]
)
def test_checked_navigation_avoids_driver_round_trip(monkeypatch, magic):
    monkeypatch.setattr(browser, "_driver_room", lambda: 1)
    payload = magic + b"x" * 68000
    with browser.Browser(["psbank.ru"]) as b:
        b.bank_client = client(payload)
        assert b.verified(route()) == dict(status=204, body=b"")
        assert b.direct == {URL: payload}
        assert b.remaining == 2 * browser.MAX_BYTES - len(payload)
        b._begin_page()
        assert not b.direct
        monkeypatch.setattr(browser, "MAX_BYTES", len(payload) - 1)
        assert b.verified(route()) == "aborted"
        assert not b.direct and b.truncated


@pytest.mark.parametrize(
    ("args", "status", "payload"),
    [
        ({"navigation": False}, 200, b"%PDF-1.7"),
        ({"method": "HEAD"}, 200, b"%PDF-1.7"),
        ({"parent": object()}, 200, b"%PDF-1.7"),
        ({}, 206, b"%PDF-1.7"),
        ({}, 200, b"<html>file.pdf</html>"),
        ({}, 200, b"PK text"),
    ],
)
def test_never_capture_partial_or_nested_request(args, status, payload):
    with browser.Browser(["psbank.ru"]) as b:
        b.bank_client = client(payload, status)
        assert b.verified(route(**args))["status"] == status
        assert not b.direct


def test_direct_attachments_share_the_download_cap(monkeypatch):
    monkeypatch.setattr(browser, "MAX_BYTES", 15)
    with browser.Browser(["psbank.ru"]) as b:
        b.bank_client = client(b"%PDF-1.7")
        assert b.verified(route())["status"] == 204
        assert b.verified(route(url=URL + "2")) == "aborted"
        assert b.truncated and "вложений" in b.reason


def test_driver_accounts_for_nested_fulfills_and_recovers(monkeypatch):
    monkeypatch.setattr(browser, "_driver_room", lambda: 9)
    with browser.Browser(["psbank.ru"]) as b:
        b.bank_client = client(b"12345")

        def nested(**kwargs):
            assert b.in_flight == 5
            assert b.verified(route()) == "aborted"
            raise browser.Error("ERR_ABORTED")

        first = route()
        first.fulfill = nested
        monkeypatch.setattr(b, "_visit", lambda *args: b.verified(first))
        with pytest.raises(ValueError, match="лимит памяти"):
            b.visit(URL)
        assert b.in_flight == 0 and not b.direct
        b._begin_page()
        assert b.verified(route())["body"] == b"12345"
        assert not b.truncated


def test_stop_stream_before_allocating_entire_large_script(monkeypatch):
    monkeypatch.setattr(browser, "_driver_room", lambda: 8000)

    class Heavy(httpx.SyncByteStream):
        def __iter__(self):
            yield b" " * 65536
            raise AssertionError("reading beyond the driver budget")

    with browser.Browser(["psbank.ru"]) as b:
        b.bank_client = httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, stream=Heavy())
            )
        )
        assert b.verified(route(navigation=False)) == "aborted"
        assert b.truncated and not b.direct
