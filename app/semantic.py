"""Private index of public service labels. Only the Polza gateway can make paid calls."""

import hashlib
import json
import math
import os

from . import catalog, config, db, polza
from .documents import service
from .terms import SERVICES

MODEL = os.getenv("EMBEDDING_MODEL", "qwen/qwen3-embedding-8b")


def vectorize(labels):
    out = polza.call(
        "/embeddings", {"model": MODEL, "input": labels}, "embedding"
    ).json()
    items = sorted(out["data"], key=lambda x: x["index"])
    if [x["index"] for x in items] != list(range(len(labels))):
        raise ValueError("Incomplete embedding response")
    vectors = [item["embedding"] for item in items]
    if (
        not vectors
        or not vectors[0]
        or not all(
            len(v) == len(vectors[0]) and all(math.isfinite(x) for x in v)
            for v in vectors
        )
    ):
        raise ValueError("Invalid embedding")
    return vectors


def nearest(label, limit=5):
    if not config.key() or not db.url():
        return fallback(label, limit)
    catalog_labels = {k: v[0] for k, v in SERVICES.items() if k != "other"}
    version = (
        hashlib.sha256(
            json.dumps([MODEL, sorted(catalog_labels.items())]).encode()
        ).hexdigest()
        + "/"
    )
    query = label.strip()[:500]
    if not query:
        return []
    with db.connect() as conn:
        cached = {
            r[0]
            for r in conn.execute(
                "select label from concepts where label like %s", (version + "%",)
            )
        }
    missing = {
        version + k: v for k, v in catalog_labels.items() if version + k not in cached
    }
    keys = list(missing)
    vectors = vectorize([*missing.values(), query])
    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.executemany(
                "insert into concepts values(%s,%s::vector) on conflict do nothing",
                [(k, json.dumps(v)) for k, v in zip(keys, vectors)],
            )
        rows = conn.execute(
            "select label from concepts where label like %s order by embedding <=> %s::vector limit %s",
            (version + "%", json.dumps(vectors[-1]), limit),
        )
        return [(key[len(version) :], SERVICES[key[len(version) :]]) for (key,) in rows]


def fallback(label, limit):
    return sorted(SERVICES.items(), key=lambda x: -catalog.similar(label, x[1][0]))[
        :limit
    ]


def candidates(label, limit=5):
    try:
        items = nearest(label, limit)
        hit = service(label)
        if hit:
            return [(hit, SERVICES[hit]), *[i for i in items if i[0] != hit]][:limit]
        return items
    except Exception:
        return fallback(label, limit)
