"""A browser infrastructure timeout must never retry a business assertion."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from qa.browser.scenario import start_browser


def test_retry_uses_a_new_profile_and_cleans_up_before_another_attempt():
    calls = []
    first = AsyncMock()
    first.start.side_effect = TimeoutError
    ready = AsyncMock()

    def create(number):
        calls.append(number)
        if number == 1:
            return first
        first.kill.assert_awaited_once()
        return ready

    assert asyncio.run(start_browser(create)) is ready
    assert calls == [1, 2]
    ready.start.assert_awaited_once()
    ready.kill.assert_not_awaited()
    ready.new_page.assert_not_awaited()


@pytest.mark.parametrize(
    "error,attempts", [(TimeoutError, 2), (RuntimeError, 1), (AssertionError, 1)]
)
def test_repeated_timeout_and_any_other_failure_are_blocking(error, attempts):
    opened = []

    def create(number):
        session = AsyncMock()
        session.start.side_effect = error
        opened.append(session)
        return session

    with pytest.raises(error):
        asyncio.run(start_browser(create))
    assert len(opened) == attempts
    for session in opened:
        session.kill.assert_awaited_once()
        session.new_page.assert_not_awaited()


def test_no_retry_if_failed_session_could_not_be_closed():
    broken = AsyncMock()
    broken.start.side_effect = TimeoutError
    broken.kill.side_effect = RuntimeError("close")
    with pytest.raises(RuntimeError, match="close"):
        asyncio.run(start_browser(lambda n: broken))
    broken.start.assert_awaited_once()
