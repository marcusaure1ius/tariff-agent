import httpx
import pytest

from qa import stage_build as stage

REV = "a" * 40
GOOD = dict(test=True, version="1.0.0-dev", commit=REV[:12])


@pytest.fixture
def site(monkeypatch):
    status = {"body": dict(GOOD, private="irrelevant"), "status": 200}

    def handler(request):
        assert str(request.url) == stage.parallel.STAGE + "/api/build"
        assert request.method == "GET"
        assert (
            "authorization" not in request.headers and "cookie" not in request.headers
        )
        return httpx.Response(
            status["status"],
            json=status["body"],
            headers={"location": "https://example.org/"},
        )

    client = httpx.Client

    def isolated(**kw):
        assert not kw["trust_env"] and not kw["follow_redirects"]
        return client(transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(httpx, "Client", isolated)
    monkeypatch.setattr(stage.board, "now", lambda: "2026-12-30T06:00:00Z")
    monkeypatch.setattr(stage.release, "git", lambda *a: REV)
    writes = {}
    monkeypatch.setattr(stage.board, "local_state", writes.__setitem__)
    return status, writes


def test_report_lists_only_public_build_properties(site):
    _, writes = site
    stage.publish()
    assert writes == dict(
        deployment=dict(version="1.0.0-dev", commit=REV[:12], at=stage.board.now())
    )


def test_mismatch_reports_actual_test_commit_and_exits_unsuccessfully(site):
    state, writes = site
    state["body"]["commit"] = "c" * 12
    with pytest.raises(ValueError, match="отличается"):
        stage.publish()
    assert writes["deployment"]["commit"] == "c" * 12


@pytest.mark.parametrize(
    "fields",
    [
        dict(test=False),
        dict(test=1),
        dict(version=2),
        dict(version="<script>"),
        dict(commit="f" * 11),
        dict(commit="not-a-commit"),
    ],
)
def test_invalid_status_cannot_replace_the_last_verified_stamp(fields, site):
    state, writes = site
    state["body"].update(fields)
    with pytest.raises(ValueError):
        stage.publish()
    assert not writes


def test_no_login_and_no_following_a_redirect(site):
    state, writes = site
    state["status"] = 302
    with pytest.raises(httpx.HTTPStatusError):
        stage.publish()
    assert not writes
