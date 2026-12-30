from random import Random

import pytest

from app import journal
from app.news_storage import MAX, START, STEP, layout, signature, write


def test_retain_original_positions_during_incremental_changes():
    versions = list("abcdef")
    points = layout(None, versions)
    original = list(zip(points, versions, strict=True))
    result = layout(original, list("12abzdef98"))
    assert result[2:4] == points[:2]
    assert result[5:8] == points[3:]
    assert result[0] == points[0] - 2 * STEP
    assert result[-1] == points[-1] + 2 * STEP
    assert layout(original, []) == []
    assert layout(original, ["other"]) == [START + STEP]
    assert layout([(1, "l"), (2, "r")], ["l", "x", "r"]) == layout(
        None, ["l", "x", "r"]
    )


def test_sparse_positions_remain_ordered_after_repeats_and_splits():
    rng = Random(987)
    versions = list("bababababa")
    previous = None
    for _ in range(180):
        points = layout(previous, versions)
        assert len(points) == len(versions)
        assert sorted(set(points)) == points and all(0 < k < MAX for k in points)
        previous = list(zip(points, versions, strict=True))
        assert layout(previous, versions) == points
        if rng.random() < 0.2:
            rng.shuffle(versions)
        index = rng.randrange(len(versions) + 1)
        versions[index : index + rng.randrange(4)] = rng.choices(
            "abcdefgh", k=rng.randrange(6)
        )
    # Split the same leading and middle gaps beyond the initial stride.
    previous = [(START, 1), (START + STEP, 2)]
    for label in range(3, 82):
        values = [1, label, *(key for _, key in previous[1:])]
        points = layout(previous, values)
        assert sorted(set(points)) == points
        previous = list(zip(points, values, strict=True))


def test_storage_validates_its_own_row_contract():
    assert signature({"a": 1, "metadata": {"b": [], "c": 3}}) == signature(
        {"metadata": {"c": 3, "b": []}, "a": 1}
    )
    assert signature({"title": "Статья"}) != signature({"title": "Уточнение"})
    for wrong in ({}, ["bad"], [None]):
        with pytest.raises(ValueError):
            write(None, wrong, None)
    with pytest.raises(ValueError):
        journal.append(None, "news", {})
    with pytest.raises(ValueError):
        signature({"score": float("nan")})
