"""Small end-to-end concurrency sample on a release host with a scheduled sweep.

Never starts a collection, enables a model, touches an existing task or logs an
utterance. Use --idle for a separately labelled dry run against the same host.
"""

import argparse
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from qa.check_api import FILTER
from qa.parallel import STAGE, logout
from qa.voice_benchmark import inspect_text, samples


def session(client, revision, idle):
    now = time.perf_counter

    def query(path, body=None, **options):
        return (
            client.request(
                "GET" if body is None else "POST", "/api/" + path, json=body, **options
            )
            .raise_for_status()
            .json()
        )

    def assert_host():
        build = query("build")
        if (
            build.get("test") is not True
            or not re.fullmatch(r"[0-9a-f]{12,40}", revision)
            or build["commit"] != revision[:12]
        ):
            raise ValueError("Expected exact test image")

    assert_host()
    user, password = Path(".local/test-stage/access.txt").read_text().splitlines()[:2]
    query("login", dict(username=user, password=password))
    api = None
    try:
        first = query("overview/activity")
        if first["running"] == idle:
            raise ValueError("Schedule activity does not match the requested sample")
        voice = samples("dictation")
        api = query(
            "access/clients",
            dict(
                action="create",
                label="Проверка под нагрузкой " + revision[:12],
                audience="data",
                hours=1,
            ),
        )
        gate = threading.Barrier(7, timeout=15)
        t0 = now()

        def part(name):
            gate.wait()
            started = now()
            if name == "voice":
                res = (
                    client.post(
                        "/api/audio/transcriptions",
                        content=voice,
                        headers={"Content-Type": "application/octet-stream"},
                    )
                    .raise_for_status()
                    .json()
                )
                info = inspect_text("dictation", res["text"])
            elif name == "matrix":
                m = query(
                    "compare",
                    dict(
                        service="person",
                        region="Москва",
                        segment="ЮЛ",
                        as_of=FILTER["as_of"],
                        detail=True,
                    ),
                )
                assert any(
                    x.get("cell") == "F31" and x.get("amount") == 1.9 for x in m["rows"]
                )
                info = dict(verified=len(m["rows"]))
            elif name == "indices":
                day = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
                chart = query(
                    "indices",
                    dict(
                        start=day,
                        end=day,
                        terms=dict(region="Москва", customer="existing"),
                    ),
                )
                assert len(chart["members"]) == 20
                info = dict(quotes=len(chart["detail"]["quotes"]))
            elif name in {"rates", "news"}:
                plan = dict(
                    question="Проверь официальные условия на дату"
                    if name == "rates"
                    else "Какие новости рынка?",
                    banks=["bspb"] if name == "rates" else [],
                    readers=[name],
                    steps=1,
                    model=False,
                    product="rko",
                )
                if name == "rates":
                    plan["published"] = {"rates": FILTER}
                run = query("research", plan)
                queued = round(now() - started, 3)
                while run["status"] in ("queued", "running") and now() - started < 150:
                    time.sleep(0.6)
                    run = query("research/" + run["id"])
                assert (
                    run["status"] == "done"
                    and run["local"]
                    and run["spent"] == run["reserved"] == 0
                    and run["outputs"]
                )
                if name == "rates":
                    assert any(
                        x["amount"] == "1.9"
                        for x in run["outputs"][0]["published"]["items"]
                    )
                info = dict(
                    seconds_to_queue=queued,
                    steps=run["done"],
                    tokens=0,
                    result_count=run["outputs"][0]["count"],
                )
            elif name == "data":
                with httpx.Client(timeout=120, trust_env=False) as c:
                    data = (
                        c.get(
                            STAGE + "/v1/tariffs",
                            headers={"Authorization": "Bearer " + api["token"]},
                            params=FILTER,
                        )
                        .raise_for_status()
                        .json()
                    )
                    assert any(
                        row["amount"] == "1.9" and row["evidence"]["cell"] == "F31"
                        for row in data["items"]
                    )
                    assert c.get(STAGE + "/v1/tariffs").status_code == 401
                    assert (
                        c.post(
                            STAGE + "/v1/responses",
                            headers={"Authorization": "Bearer " + api["token"]},
                            json={},
                        ).status_code
                        == 403
                    )
                    info = dict(verified=data["total"], denied=[401, 403])
            else:
                pulse = query("overview/activity")
                assert pulse["running"] == first["running"]
                info = dict(collecting=pulse["running"])
            return dict(
                name=name,
                start=round(started - t0, 3),
                seconds=round(now() - started, 3),
                **info,
            )

        with ThreadPoolExecutor(max_workers=7) as pool:
            results = list(
                pool.map(
                    part,
                    ["voice", "rates", "news", "data", "matrix", "indices", "activity"],
                )
            )
        after = query("overview/activity")
        assert_host()
        assert after["running"] == first["running"]
        assert idle or after["checkpoint"][0] == first["checkpoint"][0]
        return dict(
            build=revision[:12],
            active=first["running"],
            started=first["time"],
            ended=after["time"],
            same_run=not idle,
            job=first["checkpoint"][0] if not idle else None,
            elapsed=round(now() - t0, 3),
            results=results,
        )
    finally:
        try:
            if api:
                query("access/clients", dict(action="revoke", id=api["id"]))
                assert (
                    client.get(
                        "/v1/directory",
                        headers={"Authorization": "Bearer " + api["token"]},
                    ).status_code
                    == 401
                )
        finally:
            logout(client)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    parser.add_argument("--idle", action="store_true")
    args = parser.parse_args()
    with httpx.Client(
        base_url=STAGE, headers={"X-Tariff": "local"}, trust_env=False, timeout=120
    ) as client:
        print(json.dumps(session(client, args.revision, args.idle), ensure_ascii=False))
