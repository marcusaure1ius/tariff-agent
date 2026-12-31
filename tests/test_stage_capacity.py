"""Record only the time, observed build, threshold and rounded free space."""

import io

import pytest

from qa import stage_capacity as space

MIB = space.MIB


@pytest.fixture
def local(monkeypatch):
    records = {}
    monkeypatch.setattr(space.board, "local_state", records.__setitem__)
    monkeypatch.setattr(
        space.stage_build,
        "stamp",
        lambda: dict(commit="3" * 12, at="2026-12-31T06:10:00Z", version="1.0.0-dev"),
    )
    return records


@pytest.mark.parametrize(
    "value",
    [
        "",
        "0 1",
        "-1234",
        "1.0",
        "0123",
        " 123\n456",
        "123\n\n",
        "12GB",
        "/dev/example 12",
        "1" + " " * 65,
        False,
        "1" * 32,
    ],
)
def test_reject_ambiguous_input(local, value):
    with pytest.raises(ValueError):
        space.record(value)
    assert not local


@pytest.mark.parametrize(
    "amount", [0, 1, 8523 * MIB, 9216 * MIB - 1, 9216 * MIB, 11473 * MIB + 2]
)
def test_boundary_at_both_real_checks(local, amount):
    assert (
        space.stage_update.MIN_FREE_BYTES
        == space.snapshot_test.MIN_FREE_BYTES
        == 9 * 1024**3
    )
    row = space.record(f"  {amount}\n")
    assert row == {
        "at": "2026-12-31T06:10:00Z",
        "commit": "3" * 12,
        "availableMiB": amount // MIB,
        "requiredMiB": 9216,
    }
    assert local["stageSpace"] == row and local["deployment"]["commit"] == row["commit"]
    assert set(local) == {"stageSpace", "deployment"}


def test_stricter_snapshot_wins_without_rounding_down(local, monkeypatch):
    monkeypatch.setattr(space.snapshot_test, "MIN_FREE_BYTES", 9 * 1024**3 + 1)
    assert space.record(str(9 * 1024**3))["requiredMiB"] == 9217


def test_unreachable_stamp_does_not_replace_last_reading(local, monkeypatch):
    def absent():
        raise ValueError("bad stamp")

    monkeypatch.setattr(space.stage_build, "stamp", absent)
    with pytest.raises(ValueError):
        space.record("123456")
    assert not local


def test_failure_is_visible_and_blocks_caller(local, monkeypatch, capsys):
    monkeypatch.setattr(space.sys, "stdin", io.StringIO("0\n"))
    with pytest.raises(SystemExit) as stop:
        space.main()
    assert stop.value.code == 2
    assert local["stageSpace"]["availableMiB"] == 0
    assert "0 / 9216 MiB" in capsys.readouterr().out
