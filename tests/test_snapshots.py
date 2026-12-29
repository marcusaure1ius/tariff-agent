import asyncio

import pytest

from app import snapshots, store


def test_one_expensive_snapshot_at_a_time_including_last_chunk():
    async def exercise():
        writing = asyncio.Event()
        release = asyncio.Event()
        events = []

        async def app(scope, receive, send):
            events.append(scope["path"])
            if scope["path"] == "/api/state":
                await send({"type": "http.response.body", "more_body": False})

        async def send(_):
            writing.set()
            await release.wait()

        wrapped = snapshots.Capacity(app)

        async def call(path):
            await wrapped({"type": "http", "path": path}, None, send)

        first = asyncio.create_task(call("/api/state"))
        await writing.wait()
        next_request = asyncio.create_task(call("/api/compare"))
        await asyncio.sleep(0)
        await asyncio.wait_for(call("/api/health"), timeout=1)
        await asyncio.wait_for(call("/api/overview/activity"), timeout=1)
        assert events == ["/api/state", "/api/health", "/api/overview/activity"]
        release.set()
        await asyncio.gather(first, next_request)
        assert events[-1] == "/api/compare"

    asyncio.run(exercise())


def test_cancellation_and_failure_never_block_other_readers():
    async def exercise():
        entered = asyncio.Event()

        async def app(scope, receive, send):
            if scope["path"] == "/internal/v1/ask":
                entered.set()
                await asyncio.Event().wait()
            if scope["path"] == "/api/state":
                raise ValueError("failed")

        wrapped = snapshots.Capacity(app)

        async def call(path):
            await wrapped({"type": "http", "path": path}, None, None)

        task = asyncio.create_task(call("/internal/v1/ask"))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(ValueError):
            await asyncio.wait_for(call("/api/state"), timeout=1)
        await asyncio.wait_for(call("/api/profiles"), timeout=1)

    asyncio.run(exercise())


def test_projection_declarations_and_file_fallback():
    assert "check_history" in snapshots.TARIFFS
    assert set(snapshots.TARIFFS) <= set(snapshots.DASHBOARD)
    assert not {"queue", "jobs", "check_history", "news"} & set(snapshots.PROFILES)
    with pytest.raises(ValueError):
        snapshots.read()
    with store.LOCK:
        state = store.load()
        state.update(untouched={"id": "marker"}, docs=[{"title": "Тариф"}])
        store.commit(state)
    with store.LOCK:
        limited = store.load("preferences")
        limited["preferences"]["ИП"] = "Пакет"
        store.commit(limited)
    assert snapshots.profiles()["docs"] == state["docs"]
    assert store.load()["untouched"] == state["untouched"]
    assert store.load()["preferences"] == {"ИП": "Пакет"}


def test_same_application_limits_inbox_reads_after_server_restarts():
    """scripts/e2e runs two uvicorn loops against the same imported app."""

    busy = 0
    completed = 0

    async def handler(scope, receive, send):
        nonlocal busy, completed
        busy += 1
        try:
            assert busy == 1
            await asyncio.sleep(0)
            completed += 1
        finally:
            busy -= 1

    wrapped = snapshots.Capacity(handler)

    async def run():
        await asyncio.gather(
            *(
                wrapped({"type": "http", "path": "/api/inbox"}, None, None)
                for _ in range(5)
            )
        )

    asyncio.run(run())
    asyncio.run(run())
    assert completed == 10
