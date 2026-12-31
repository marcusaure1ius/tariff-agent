"""Render and validate two artificial documents for tests/wb-review.mjs."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from wb_fixture import package, vote

from qa import wb_review as review
from qa.labels import wb_label as label


def sample(folder, mp):
    batch = package(folder, mp)
    for model in label.base.MODELS:
        vote(batch.target, batch.record["questions"], model)
    packet, sources, votes = review.assemble(folder, batch.plan)
    packet["cards"].sort(key=lambda c: not c["anchors"])
    # Force an extra navigation step on the hand-entered page.
    packet["cards"][1]["pages"] *= 2
    return packet, sources, votes


if __name__ == "__main__":
    with TemporaryDirectory() as root, pytest.MonkeyPatch.context() as monkeypatch:
        p, s, v = sample(Path(root).resolve(), monkeypatch)
        if sys.argv[1:] == ["render"]:
            sys.stdout.buffer.write(review.render(p))
        elif sys.argv[1:] == ["check"]:
            response = json.load(sys.stdin, object_pairs_hook=label.base.unique)
            print(json.dumps(review.check(p, response, s, v)))
        else:
            sys.exit("Expected render or check")
