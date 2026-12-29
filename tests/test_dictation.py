import runpy
from pathlib import Path

import pytest

from app import dictation
from asr import decoder, package


def test_test_speech_secret_never_changes_existing_values(tmp_path, capsys):
    profile = tmp_path / ".env.test"
    code = runpy.run_path("scripts/test-secrets.py")
    code["generate"](tmp_path)
    assert "TEST_ASR_TOKEN=" in profile.read_text()
    original = "TEST_AGENT_TOKEN=test-only\nTEST_DB_PASSWORD=sample\n"
    profile.write_text(original)
    assert code["add_speech"](profile)
    changed = profile.read_text()
    assert changed.startswith(original) and changed.count("TEST_ASR_TOKEN=") == 1
    assert not code["add_speech"](profile)
    assert profile.read_text() == changed
    assert "test-only" not in capsys.readouterr().out
    profile.chmod(0o644)
    with pytest.raises(SystemExit):
        code["add_speech"](profile)


def test_decoder_file_dimension_and_container_boundaries():
    assert decoder.MAX_BYTES == dictation.MAX_BYTES == 2880000
    assert decoder.MIN_BYTES == dictation.MIN_BYTES == 8000
    image = Path("asr/Dockerfile").read_text()
    assert "USER 11002:11002" in image and "COPY app" not in image
    assert "models/en-ru-uk.tzf.gz" in package.FILES
    assert len(package.FILES) == 2
    compose = Path("compose.test.yaml").read_text()
    definition = compose.split("\n  radar-test-speech:", 1)[-1].split("\nvolumes:", 1)[
        0
    ]
    assert "networks: [speech]" in definition and "mem_limit: 300m" in definition
    assert all(
        key not in definition
        for key in ("DATABASE_URL", "ports:", "volumes:", "AGENT_TOKEN", "*core")
    )
    assert "\n  speech:\n    internal: true" in compose


def test_three_decodes_wait_in_order_and_cancelled_audio_never_reaches_service(
    monkeypatch,
):
    import asyncio

    from fastapi import HTTPException

    async def series():
        lock = asyncio.Lock()
        monkeypatch.setattr(dictation, "_DECODER", lock)
        started = asyncio.Event()
        unblock = asyncio.Event()
        finished = []

        class Client:
            def __init__(self, disconnected):
                self.gone = disconnected

            async def is_disconnected(self):
                return self.gone

        async def job(i, disconnected=False):
            async with dictation.reserve(), dictation.turn(Client(disconnected)):
                if i == 1:
                    started.set()
                    await unblock.wait()
                finished.append(i)

        first = asyncio.create_task(job(1))
        await started.wait()
        second = asyncio.create_task(job(2))
        third = asyncio.create_task(job(3))
        await asyncio.sleep(0)
        assert dictation._PENDING == 3
        with pytest.raises(HTTPException) as err:
            await job(4)
        assert err.value.status_code == 429 and not finished
        unblock.set()
        await asyncio.gather(first, second, third)
        with pytest.raises(HTTPException) as err:
            await job(5, True)
        assert err.value.status_code == 499
        assert finished == [1, 2, 3] and not lock.locked() and not dictation._PENDING
        await lock.acquire()
        queued = asyncio.create_task(job(6))
        await asyncio.sleep(0)
        queued.cancel()
        with pytest.raises(asyncio.CancelledError):
            await queued
        lock.release()
        assert dictation._PENDING == 0
        await job(7)
        assert finished == [1, 2, 3, 7]

    asyncio.run(series())


def test_voice_benchmark_discerns_decimals_and_has_a_reference_for_each_clip():
    from qa.voice_benchmark import CASES, GROUPS, inspect_text

    assert set(CASES) == set(GROUPS)
    assert "2%" in inspect_text("high", "0,2%")["missing"]
    assert "0,2%" in inspect_text("low", "2%")["missing"]
    assert "2%" in inspect_text("high", "12%")["missing"]
    assert "0,2%" not in inspect_text("low", "0.2 %")["missing"]
    assert (
        inspect_text("rank", "9:30 Альфа овернайт 50 миллионов при выходе из тройки")[
            "missing"
        ]
        == []
    )
