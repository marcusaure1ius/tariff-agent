"""Reproduce test-only concurrency without writing tariff or profile data.

Run alongside tests/application.mjs on an idle, non-scheduled test build.
Only aggregate timings, counts and pass/fail are logged.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep

import httpx

STAGE = "https://radar-test.aimolniya.ru"


def logout(client):
    """Retry only the idempotent session cleanup during a gateway outage."""
    if str(client.base_url).rstrip("/") not in {STAGE, "http://127.0.0.1:18731"}:
        raise ValueError("Expected the test origin")
    for delay in (0, 2, 6, 10):
        if delay:
            sleep(delay)
        try:
            reply = client.post(
                "/api/logout", json={}, follow_redirects=False, timeout=6
            )
        except httpx.TransportError:
            continue
        if reply.status_code in {502, 503, 504}:
            continue
        reply.raise_for_status()
        if reply.json().get("ok") is not True:
            raise ValueError("Сервер не подтвердил завершение тестовой сессии")
        return
    raise RuntimeError("Не удалось закрыть тестовую сессию после повторных попыток")


def exercise(commit, *, base=STAGE):
    if base not in {STAGE, "http://127.0.0.1:18731"}:
        raise ValueError("Only an isolated test build is allowed")
    folder = "test-stage" if base == STAGE else "test-local"
    with httpx.Client(
        base_url=base, headers={"x-tariff": "local"}, timeout=45, trust_env=False
    ) as client:
        build = client.get("/api/build").raise_for_status().json()
        assert build["test"] and len(commit) >= 12 and build["commit"] == commit[:12]
        user, secret = Path(".local", folder, "access.txt").read_text().splitlines()[:2]
        client.post(
            "/api/login", json={"username": user, "password": secret}
        ).raise_for_status()

        def probe(uri, params=None):
            start = monotonic()
            response = client.request(
                "GET" if params is None else "POST", "/api/" + uri, json=params
            ).raise_for_status()
            print(
                uri.split("&doc=")[0],
                response.status_code,
                round(monotonic() - start, 2),
                len(response.content),
                flush=True,
            )
            return response.json()

        try:
            first = probe("state?view=desk")
            assert not first["running"], "Use an idle stand for snapshot equivalence"
            with ThreadPoolExecutor(max_workers=3) as pool:
                full = pool.submit(probe, "state")
                matrix = pool.submit(
                    probe, "compare", {"region": "Москва", "detail": True}
                )
                activity = pool.submit(probe, "overview/activity")
                assert activity.result(timeout=10)
                assert "references" in matrix.result()
                data = full.result()
            last = probe("state?view=desk")
            assert not data["running"] and not last["running"]
            for view in (first, last):
                assert view["rows"] == data["rows"]
                assert [x["id"] for x in view["review"]["questions"]] == [
                    x["id"] for x in data["review"]["questions"]
                ]
                keys = ("id", "hash", "title", "bank", "date", "active")
                assert [tuple(d[k] for k in keys) for d in view["docs"]] == [
                    tuple(d[k] for k in keys) for d in data["docs"]
                ]
                assert [d["rowCount"] for d in view["docs"]] == [
                    len(d["rows"]) for d in data["docs"]
                ]
                assert view["history"] == data["history"]
            document = data["docs"][0]
            assert probe("state?view=document&doc=" + document["id"]) == document
            print(
                build["commit"],
                len(data["docs"]),
                "documents",
                len(data["rows"]),
                "verified rates",
                len(data["news"]),
                "articles",
                data["review"]["total"],
                "questions",
            )
        finally:
            logout(client)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("commit")
    cli.add_argument("--local", action="store_true")
    args = cli.parse_args()
    exercise(args.commit, base="http://127.0.0.1:18731" if args.local else STAGE)
