"""Short-lived wire cache for shared PostgreSQL collections in one web worker.

Every read still selects all requested keys and versions in one statement.
Only a matching tuple can skip transferring its JSON column. Decode a fresh
object for every caller, including on cache hits. No user-specific response,
preferences, report or access decisions enter this cache.
"""

import time
import zlib
from collections import OrderedDict
from threading import Lock

from .queue_metrics import QueueMetrics

PUBLIC = frozenset({"docs", "checks", "check_history", "history", "products", "news"})
MAX_COLLECTION = 12 * 1024 * 1024
LIMIT = 6 * 1024 * 1024
TTL = 120

# These are transient tuple identifiers, never business keys. The cache is
# destroyed with its connection pool. A moved tuple or a server restart misses.
VERSION = (
    "concat_ws('/', pg_postmaster_start_time()::text, current_database(), "
    "current_user, tableoid::text, xmin::text, ctid::text)"
)


def _cost(value):
    if isinstance(value, tuple):
        # Compressed books, plus bytes headers and the tuple's references.
        return 48 + sum(48 + len(book) for book in value)
    return len(value)


class Books:
    """Read a large registry in order without pinning a copy per SQL connection.

    The DB returns each ordinal explicitly. Cache small JSON arrays, so a
    warm read also never needs a buffer the size of the complete directory.
    """

    def __init__(self, cache, known, decode):
        self.cache = cache
        self.known = known.get("docs")
        self.decode = decode
        self.revision = None
        self.records = {}
        self.pending = []
        self.length = 0
        self.size = 48
        self.blocks = [] if cache is not None else None

    def add(self, label, data):
        index, revision = label.split(":", 1)
        pos = int(index)
        if self.revision is not None and self.revision != revision:
            raise RuntimeError("Разные версии реестра в одном снимке")
        self.revision = revision
        if pos == 0:
            # LEFT JOIN emits a sentinel for a cache hit or an empty array.
            return
        self.records[pos] = self.decode(data)
        if self.blocks is not None:
            if len(data) > MAX_COLLECTION or pos != len(self.records):
                self.blocks = None
                self.pending.clear()
                return
            self.pending.append(data)
            self.length += len(data)
            if self.length >= 256 * 1024:
                self.flush()

    def flush(self):
        if self.pending:
            block = zlib.compress(b"[" + b",".join(self.pending) + b"]", 1)
            self.pending.clear()
            self.length = 0
            self.size += 48 + len(block)
            if self.size <= self.cache.budget:
                self.blocks.append(block)
            else:
                self.blocks = None

    def finish(self):
        if self.known and self.known[0] == self.revision and not self.records:
            blocks = self.known[1]
            if isinstance(blocks, bytes):
                return self.decode(zlib.decompress(blocks))
            return [doc for b in blocks for doc in self.decode(zlib.decompress(b))]
        self.flush()
        result = [self.records[i] for i in range(1, len(self.records) + 1)]
        if self.blocks:
            self.cache.save_books(self.revision, tuple(self.blocks))
        return result


class RuleLabels:
    """Bounded public news projections. A shared label may cover many articles.

    No text, URLs, personal queries or model results are retained. Keep the
    leading window when full so a linear scan cannot evict its own next hit.
    """

    def __init__(self, budget=8 * 1024 * 1024):
        self.lock = Lock()
        self.labels = {}
        self.keys = {}
        self.size = 0
        self.budget = budget
        self.context = None

    def get(self, context, key):
        with self.lock:
            if self.context != context:
                self.keys.clear()
                self.labels.clear()
                self.size = 0
                self.context = context
            return self.keys.get(key)

    def save(self, context, key, patch):
        with self.lock:
            if self.context != context or key in self.keys:
                return
            # Account for the digest, dictionary slots and interned bytes.
            cost = 160 + (0 if patch in self.labels else len(patch) + 128)
            if self.size + cost <= self.budget and len(patch) <= 4096:
                self.keys[key] = self.labels.setdefault(patch, patch)
                self.size += cost


class SharedReads:
    def __init__(self, budget=LIMIT):
        self.entries = OrderedDict()
        self.budget = budget
        self.size = 0
        self.lock = Lock()
        self._metrics = None
        self.rule_labels = RuleLabels()

    def remember_metrics(self, revision, metrics):
        """Only a bounded set of anonymous counters. Never put the queue in PUBLIC."""
        if not isinstance(metrics, QueueMetrics):
            raise TypeError("Only queue counters are allowed")
        if len(metrics) > min(self.budget, 65536):
            return
        with self.lock:
            self._metrics = revision, metrics, time.monotonic() + TTL

    def known_metrics(self):
        with self.lock:
            if self._metrics is not None and self._metrics[2] <= time.monotonic():
                self._metrics = None
            return self._metrics[:2] if self._metrics is not None else None

    @staticmethod
    def key(name, calculator, *, desk=False):
        # Reduced history must never satisfy a request for complete source logs.
        projected = (calculator and name == "docs") or (
            desk and name == "check_history"
        )
        return (name, bool(projected))

    def known(self, collections, calculator, *, desk=False):
        # Pin only the immutable compressed buffers needed by this query. A
        # simultaneous response can evict an entry without changing these bytes.
        now = time.monotonic()
        result = {}
        with self.lock:
            for key, (_, data, until) in tuple(self.entries.items()):
                if until <= now:
                    self.size -= _cost(data)
                    del self.entries[key]
            for name in collections:
                key = self.key(name, calculator, desk=desk)
                if key in self.entries:
                    self.entries.move_to_end(key)
                    result[name] = self.entries[key][:2]
        return result

    def save(self, name, calculator, revision, data, *, desk=False):
        if name not in PUBLIC or not (512 <= len(data) <= MAX_COLLECTION):
            return
        compressed = zlib.compress(data, 1)
        key = self.key(name, calculator, desk=desk)
        self._remember(key, revision, compressed)

    def save_books(self, revision, blocks):
        self._remember(self.key("docs", False), revision, blocks)

    def _remember(self, key, revision, compressed):
        size = _cost(compressed)
        if size > self.budget:
            return
        with self.lock:
            prior = self.entries.pop(key, None)
            if prior:
                self.size -= _cost(prior[1])
            while self.size + size > self.budget:
                _, (_, removed, _) = self.entries.popitem(last=False)
                self.size -= _cost(removed)
            self.entries[key] = (revision, compressed, time.monotonic() + TTL)
            self.size += size

    def resolve(self, known, calculator, name, revision, data, *, desk=False):
        if data is not None:
            self.save(name, calculator, revision, data, desk=desk)
            return data
        saved = known.get(name)
        if not saved or saved[0] != revision:
            raise RuntimeError("Нет сохранённой редакции для ответа базы")
        if isinstance(saved[1], tuple):
            # Only callers of the generic byte API need to join the arrays.
            return b"[" + b",".join(zlib.decompress(b)[1:-1] for b in saved[1]) + b"]"
        return zlib.decompress(saved[1])
