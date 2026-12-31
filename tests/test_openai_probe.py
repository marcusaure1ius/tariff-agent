"""Only generated strings and a transport double. Never touch live credentials."""

import json
import re
import sys

import pytest

from qa import openai_probe as probe

DUMMY = "sk-" + "dummy_" * 6


@pytest.fixture
def private_file(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    folder = root / ".local" / "test-stage"
    folder.mkdir(parents=True, mode=0o700)
    path = folder / "openai-test.txt"
    path.write_text(DUMMY + "\n")
    path.chmod(0o600)
    monkeypatch.setattr(probe, "ROOT", root)

    def forbidden(*args, **kwargs):
        pytest.fail("No network")

    monkeypatch.setattr(probe.gateway, "post_json", forbidden)
    return path


def test_no_implicit_live_requests(private_file, monkeypatch):
    assert probe.check("--check-file") == dict(ok=True, calls=0, file_only=True)
    assert probe.check("other")["code"] == "usage"
    private_file.unlink()
    monkeypatch.setenv("OPENAI_API_KEY", DUMMY)
    assert probe.check("--live") == dict(ok=False, code="local_file", calls=0)


@pytest.mark.parametrize(
    "invalid",
    [
        "wide",
        "shared",
        "link",
        "linked_folder",
        "two",
        "too_long",
        "other",
        "empty",
        "open_folder",
        "pipe",
    ],
)
def test_only_a_single_private_local_test_file_may_be_used(private_file, invalid):
    p = private_file
    if invalid == "wide":
        p.chmod(0o640)
    elif invalid == "open_folder":
        p.parent.chmod(0o755)
    elif invalid == "shared":
        p.with_suffix(".also").hardlink_to(p)
    elif invalid == "link":
        other = p.rename(p.with_suffix(".else"))
        p.symlink_to(other)
    elif invalid == "linked_folder":
        folder = p.parent
        other = folder.rename(folder.with_name("outside"))
        folder.symlink_to(other, target_is_directory=True)
    elif invalid == "two":
        p.write_text(DUMMY + "\n" + DUMMY)
    elif invalid == "too_long":
        p.write_text(DUMMY + "x" * 6000)
    elif invalid == "empty":
        p.write_text("")
    elif invalid == "pipe":
        p.unlink()
        probe.os.mkfifo(p)
    else:
        p.write_text("OPENAI_API_KEY=" + DUMMY)
    assert probe.check("--live") == dict(ok=False, code="local_file", calls=0)


def answer(**fields):
    return dict(
        choices=[dict(message=dict(role="assistant", **fields), finish_reason="stop")],
        usage=dict(total_tokens=30),
    )


def test_tool_and_json_are_two_real_gateway_requests_without_live_data(
    private_file, monkeypatch
):
    seen = []

    def post(url, token, payload):
        assert token == DUMMY and url == "https://api.openai.com/v1/chat/completions"
        assert payload["store"] is False and payload["model"] == probe.MODEL
        assert payload["max_completion_tokens"] == 180
        assert DUMMY not in json.dumps(payload)
        messages = payload["messages"]
        seen.append(len(messages))
        if len(seen) == 1:
            code = re.search(r"code ([0-9a-f]{8})\.", messages[0]["content"])[1]
            assert payload["tool_choice"]["function"]["name"] == "check_signal"
            return answer(
                tool_calls=[
                    dict(
                        type="function",
                        id="one",
                        function=dict(
                            name="check_signal", arguments=json.dumps(dict(code=code))
                        ),
                    )
                ]
            )
        assert payload["response_format"]["json_schema"]["strict"] is True
        assert messages[-1]["tool_call_id"] == "one"
        return answer(
            content=json.dumps(dict(result="ok", **json.loads(messages[-1]["content"])))
        )

    monkeypatch.setattr(probe.gateway, "post_json", post)
    assert probe.check("--live") == dict(
        ok=True, tool=True, structured=True, calls=2, tokens=60, model=probe.MODEL
    )
    assert seen == [1, 3]


@pytest.mark.parametrize(
    "error", ["key", "quota", "network", "untrusted", "throw", "reflected", "output"]
)
def test_one_failed_call_never_retries_or_prints_key_or_response(
    private_file, monkeypatch, capsys, error
):
    calls = []

    def post(url, token, payload):
        calls.append(True)
        if error == "throw":
            raise IOError(DUMMY)
        if error == "output":
            return answer(content="unsafe debug text")
        if error == "reflected":
            return answer(content=DUMMY)
        raise probe.gateway.RemoteFailure(error if error != "untrusted" else DUMMY)

    monkeypatch.setattr(probe.gateway, "post_json", post)
    monkeypatch.setattr(probe.logging, "disable", lambda *a: None)
    monkeypatch.setattr(sys, "argv", ["probe", "--live"])
    assert probe.main() == 1
    out = capsys.readouterr()
    assert (
        len(calls) == 1
        and DUMMY not in out.out + out.err
        and "unsafe debug" not in out.out + out.err
    )
    result = json.loads(out.out)
    assert result["ok"] is False and result["calls"] == 1
    if error != "output":
        assert result["tokens"] is None
    if error in ("network", "quota", "key"):
        assert result["code"] == error


@pytest.mark.parametrize(
    "patch",
    [
        {},
        {"amount": 590},
        {"amount": 30},
        {"amount": 790.0},
        {"start": "2027-02-01"},
        {"period": "год"},
        {"segment": "ЮЛ"},
        {"quote": "Я выдумал 790 рублей в месяц"},
        {"extra": True},
    ],
)
def test_explicit_example_compares_scope_amount_period_day_and_citation(
    private_file, monkeypatch, patch
):
    def post(url, token, payload):
        assert payload["store"] is False and payload["max_completion_tokens"] == 260
        assert probe.EXAMPLE in payload["messages"][0]["content"]
        item = dict(
            plan="Маяк",
            segment="ИП",
            amount=790,
            start="2027-03-01",
            period="месяц",
            quote="ведение счёта стоит 790 рублей в месяц",
        )
        item.update(patch)
        return answer(content=json.dumps(item))

    monkeypatch.setattr(probe.gateway, "post_json", post)
    r = probe.check("--live-example")
    assert r["calls"] == 1 and r["ok"] == (not patch)
    assert r["tokens"] == 30 and "790" not in json.dumps(r)
