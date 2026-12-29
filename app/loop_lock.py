"""Mutual exclusion for ASGI workers that may be restarted in the same process."""

import asyncio
import threading
import weakref


class LoopLock:
    def __init__(self):
        self._locks = weakref.WeakValueDictionary()
        self._guard = threading.Lock()

    def current(self) -> asyncio.Lock:
        """Callers retain the lock for their entire wait and critical section."""
        loop = asyncio.get_running_loop()
        with self._guard:
            # A contended asyncio.Lock holds a strong reference to its loop.
            # Weak values avoid retaining stopped loops after the last release.
            lock = self._locks.get(loop)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[loop] = lock
            return lock
