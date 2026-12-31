"""Materialize an already-pinned public PDF in an isolated replay directory."""

import hashlib

from app import fingerprints, store
from app.capture_contract import identity
from app.documents import read_file


def add_pdf(state, bank, role, url, data, at):
    key = hashlib.sha256(data).hexdigest()
    kind, body = read_file(data)
    if kind != "pdf":
        raise ValueError("Ожидается PDF")
    receipt = dict(
        id=role,
        url=url,
        observed=at,
        revision=identity("revision.v1", bank, url, "", "", key),
    )
    item = dict(
        id=store.uid(),
        kind=kind,
        url=url,
        hash=key,
        bank=bank,
        date=at,
        capture=receipt,
        rows=[],
        active=True,
        title="Формы банка",
    )
    (store.ROOT / "files").mkdir(exist_ok=True)
    store.save_text(key, body)
    (store.ROOT / "files" / (key + ".pdf")).write_bytes(data)
    fingerprints.describe(item, fingerprints.manifest(store.ROOT, item, body, data))
    state["docs"].append(item)
    return receipt
