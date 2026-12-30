"""Record the public build stamp of the test site on the local board."""

import json
import re

import httpx

from planning import board
from qa import parallel, quality, release


def stamp():
    # This public endpoint does not need a session. Do not follow a redirect
    # to any other site, send cookies or forward credentials.
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=12) as client:
        r = client.get(parallel.STAGE + "/api/build").raise_for_status()
    data = json.loads(r.content, object_pairs_hook=quality.unique)
    if (
        not isinstance(data, dict)
        or data.get("test") is not True
        or not isinstance(data.get("version"), str)
        or not re.fullmatch(
            r"\d{1,3}\.\d{1,3}\.\d{1,3}(?:-[a-z0-9.-]{1,24})?", data["version"]
        )
        or not isinstance(data.get("commit"), str)
        or not re.fullmatch("[0-9a-f]{12}", data["commit"])
    ):
        raise ValueError("Ожидается номер версии и коммит тестового стенда")
    return {"at": board.now(), "version": data["version"], "commit": data["commit"]}


def publish():
    sample = stamp()
    revision = release.git("rev-parse", "HEAD")
    board.local_state("deployment", sample)
    print(sample["version"], sample["commit"], sample["at"])
    if sample["commit"] != revision[:12]:
        raise ValueError("Сборка на тесте отличается от локального коммита")


if __name__ == "__main__":
    publish()
