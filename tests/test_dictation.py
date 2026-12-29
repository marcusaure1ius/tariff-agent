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
