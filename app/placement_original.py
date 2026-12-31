"""Verify a registered business PDF and its extracted text from the current visit."""

import hashlib
import json

from . import fingerprints, store
from .capture_contract import identity
from .reference_fees import current_receipt

MAX_BYTES = 1_000_000


def digest(data):
    plain = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(plain.encode()).hexdigest()


def original(book, bank, url, check, publication):
    if not book or book.bank != bank or book.kind != "book" or book.url != url:
        return None
    key, text_key = publication
    item = book.item
    if (
        item.get("bank") != bank
        or item.get("kind") != "pdf"
        or item.get("ocr")
        or item.get("clipped")
        or item.get("url") != url
        or item.get("hash") != key
        or item.get("textKey", key) != key
        or (item.get("capture") or {}).get("revision")
        != identity("revision.v1", bank, url, "", "", key)
        or any(r.get("status") == "rejected" for r in item.get("rows", ()))
        or not current_receipt(item, check, url)
    ):
        return None
    path = store.ROOT / "files" / (key + ".pdf")
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= MAX_BYTES
    ):
        return None
    with path.open("rb") as file:
        data = file.read(MAX_BYTES + 1)
    if (
        hashlib.sha256(data).hexdigest() != key
        or digest(book.blocks) != text_key
        or not fingerprints.matches_manifest(store.ROOT, item, book.blocks)
    ):
        return None
    return data
