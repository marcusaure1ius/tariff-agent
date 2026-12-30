"""Single bounded wave of authenticated reads on the exact test build.
No scheduler, spending, edits to tariffs, saved preferences or production origins.
"""

import argparse
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter

import httpx

from qa.parallel import STAGE


def check(client, revision):
    def confirm():
        build = client.get("/api/build").raise_for_status().json()
        if (
            not __debug__
            or build.get("test") is not True
            or not re.fullmatch("[a-f0-9]{12}", revision)
            or build["commit"] != revision
        ):
            raise ValueError("A specific test build is required")

    if str(client.base_url).rstrip("/") != STAGE:
        raise ValueError("Isolated test site only")
    confirm()
    if client.get("/api/profiles").status_code != 401:
        raise RuntimeError("Personal login required")
    path = Path(".local/test-stage/access.txt")
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise RuntimeError("Check permissions on test credentials")
    user, password = path.read_text().splitlines()[:2]
    client.post(
        "/api/login", json={"username": user, "password": password}
    ).raise_for_status()
    try:
        names = ["compare", "profiles", "scenario"] + ["health"] * 37
        gate = threading.Barrier(len(names), timeout=15)

        def request(name):
            gate.wait()
            start = perf_counter()
            path = "/api/" + name
            if name == "compare":
                reply = client.post(
                    path,
                    json={
                        "region": "Москва",
                        "segment": "ЮЛ",
                        "as_of": "2027-01-01",
                        "detail": True,
                    },
                )
            elif name == "scenario":
                reply = client.post(
                    path, json={"income": 500000, "card": 10000, "payments": 15}
                )
            else:
                reply = client.get(path)
            data = reply.raise_for_status().json()
            if name == "compare":
                assert any(
                    x.get("cell") == "F31" and x.get("amount") == 1.9
                    for x in data["rows"]
                )
                assert any(
                    x.get("cell") == "F7" and x.get("amount") == 590
                    for x in data["rows"]
                )
            elif name == "scenario":
                assert data["profile"]["payments"] == 15
            elif name == "profiles":
                assert len(data["presets"]) >= 12
            else:
                assert data["ok"] is True
            return round(perf_counter() - start, 3)

        with ThreadPoolExecutor(max_workers=len(names)) as executor:
            elapsed = list(executor.map(request, names))
        confirm()
        return dict(
            revision=revision,
            requests=len(names),
            successful=len(elapsed),
            slowest=max(elapsed),
            p95=sorted(elapsed)[37],
            seconds=dict(zip(names[:3], elapsed[:3], strict=True)),
        )
    finally:
        client.post("/api/logout").raise_for_status()
        assert client.get("/api/profiles").status_code == 401


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    args = parser.parse_args()
    with httpx.Client(
        base_url=STAGE,
        headers={"X-Tariff": "local"},
        trust_env=False,
        timeout=80,
        follow_redirects=False,
    ) as client:
        print(json.dumps(check(client, args.revision)))
