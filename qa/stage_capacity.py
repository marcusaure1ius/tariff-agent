"""Local-only disk reading, separate from CI and the deployment authorization."""

import re
import sys

from planning import board
from qa import snapshot_test, stage_build, stage_update

MIB = 1024**2


def parse(line):
    if (
        not isinstance(line, str)
        or len(line) >= 64
        or not re.fullmatch(r"[ \t]*(0|[1-9][0-9]{0,17})[ \t]*\n?", line)
    ):
        raise ValueError(
            "Ожидается одно число доступных байт в файловой системе тестового проекта"
        )
    return int(line) // MIB


def record(line):
    available = parse(line)
    minimum = max(snapshot_test.MIN_FREE_BYTES, stage_update.MIN_FREE_BYTES)
    needed = (minimum + MIB - 1) // MIB
    deployment = stage_build.stamp()
    snapshot = dict(
        commit=deployment["commit"],
        at=deployment["at"],
        availableMiB=available,
        requiredMiB=needed,
    )
    board.local_state("deployment", deployment)
    board.local_state("stageSpace", snapshot)
    return snapshot


def main():
    try:
        reading = record(sys.stdin.read(64))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(
        reading["commit"],
        reading["at"],
        reading["availableMiB"],
        "/",
        reading["requiredMiB"],
        "MiB",
    )
    if reading["availableMiB"] < reading["requiredMiB"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
