import httpx
import pytest

from qa import parallel


@pytest.mark.parametrize("final", [200, 502, 401, 302, 503, 504])
def test_gateway_outage_only_retries_logout(monkeypatch, final):
    waits = []
    paths = []
    monkeypatch.setattr(parallel, "sleep", waits.append)

    def server(request):
        paths.append(request.url.path)
        if len(paths) == 1:
            raise httpx.ConnectTimeout("restarting")
        if len(paths) == 2:
            return httpx.Response(502)
        return httpx.Response(final, json={"ok": True})

    with httpx.Client(
        base_url=parallel.STAGE, transport=httpx.MockTransport(server)
    ) as client:
        if final == 200:
            parallel.logout(client)
        elif final in (401, 302):
            with pytest.raises(httpx.HTTPStatusError):
                parallel.logout(client)
        else:
            with pytest.raises(RuntimeError):
                parallel.logout(client)
    assert paths == ["/api/logout"] * (4 if final in (502, 503, 504) else 3)
    assert waits == [2, 6, 10][: len(paths) - 1]


def test_wrong_host_or_unconfirmed_logout_fails():
    transport = httpx.MockTransport(lambda q: httpx.Response(200, json={"ok": False}))
    for origin, issue in [
        (parallel.STAGE, "Сервер"),
        ("https://example.org", "origin"),
    ]:
        with httpx.Client(base_url=origin, transport=transport) as client:
            with pytest.raises(ValueError, match=issue):
                parallel.logout(client)
