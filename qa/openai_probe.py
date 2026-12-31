"""Local, explicit OpenAI diagnostics. Never use application accounts or bank data."""

import json
import logging
import os
import re
import stat
import sys
from pathlib import Path

from app import model_gateway as gateway

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gpt-5.4-nano"
BASE = "https://api.openai.com/v1"
EXAMPLE = (
    "Учебный тариф «Маяк» для ИП. С 1 марта 2027 года ведение счёта "
    "стоит 790 рублей в месяц. До этого оно стоило 590 рублей в месяц. "
    "Платёж в другой банк стоит 30 рублей."
)


def local_connection():
    # A shell argument, environment or user-supplied target would expose an
    # unnecessary route for secrets. Do not consult .env or any login files.
    folder = ROOT / ".local" / "test-stage"
    if folder.resolve() != folder:
        raise PermissionError()
    parent = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(parent)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise PermissionError()
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(
            os.open("openai-test.txt", flags, dir_fd=parent), "rb"
        ) as keyfile:
            info = os.fstat(keyfile.fileno())
            if not (
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.geteuid()
                and not info.st_mode & 0o077
                and info.st_nlink == 1
                and 0 < info.st_size <= 4096
            ):
                raise PermissionError()
            raw = keyfile.read(4097)
    finally:
        os.close(parent)
    if len(raw) > 4096 or not re.fullmatch(
        rb"sk-[a-zA-Z0-9_-]{15,4000}(?:\r?\n)?", raw
    ):
        raise ValueError()
    return gateway.Connection(
        endpoint=BASE, model=MODEL, key=raw.decode("ascii").strip()
    )


def check_example(send):
    # All inputs, including the source, are constants. A correct amount
    # from another service or a previous edition is still a failure.
    reply = send(
        dict(
            messages=[
                dict(
                    role="user",
                    content=EXAMPLE
                    + "\nИзвлеки новую плату за ведение счёта в рублях. Название пакета запиши без кавычек, дату начала действия в виде YYYY-MM-DD, период одним словом. В quote помести непрерывную дословную цитату с новой платой.",
                )
            ],
            response_format=gateway.response(
                "account_fee",
                {
                    "plan": {"type": "string"},
                    "segment": {"type": "string"},
                    "amount": {"type": "integer"},
                    "start": {"type": "string"},
                    "period": {"type": "string"},
                    "quote": {"type": "string"},
                },
            ),
            max_completion_tokens=260,
        )
    )
    try:
        item = gateway.parse(reply.message["content"])
        if not isinstance(item, dict) or reply.message.get("tool_calls"):
            raise ValueError
        quote = item.pop("quote")
        if not (
            isinstance(quote, str)
            and quote in EXAMPLE
            and "790 рублей в месяц" in quote
            and type(item.get("amount")) is int
            and item
            == dict(
                plan="Маяк",
                segment="ИП",
                amount=790,
                start="2027-03-01",
                period="месяц",
            )
        ):
            raise ValueError
    except (TypeError, KeyError, ValueError):
        raise gateway.RemoteFailure("structure") from None
    return dict(ok=True, synthetic_fee=True)


def check(mode):
    if mode not in ("--check-file", "--live", "--live-example"):
        return dict(ok=False, code="usage")
    try:
        connection = local_connection()
    except (ValueError, OSError, RuntimeError):
        return dict(ok=False, code="local_file", calls=0)
    if mode == "--check-file":
        return dict(ok=True, file_only=True, calls=0)
    costs = []
    example = mode == "--live-example"
    calls = 0

    def send(payload):
        nonlocal calls
        if calls >= (1 if example else 2) or not 0 < payload[
            "max_completion_tokens"
        ] <= (260 if example else 180):
            raise gateway.RemoteFailure("budget")
        calls += 1
        answer = gateway.infer(
            gateway.Completion(
                connection=connection, payload=dict(payload, store=False)
            )
        )
        costs.append(answer.tokens)
        return answer

    try:
        result = check_example(send) if example else gateway.probe(send)
    except gateway.RemoteFailure as ex:
        result = dict(
            ok=False, code=ex.code if ex.code in gateway.ERRORS else "provider"
        )
    except Exception:
        result = dict(ok=False, code="provider")
    # An interrupted call may still be billed. Do not report its cost as zero.
    tokens = sum(costs) if len(costs) == calls and None not in costs else None
    return dict(**result, model=MODEL, calls=calls, tokens=tokens)


def main():
    logging.disable(logging.CRITICAL)
    try:
        result = check(sys.argv[1] if len(sys.argv) == 2 else "")
    except Exception:
        result = dict(ok=False, code="local_check")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
