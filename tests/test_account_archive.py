"""Restore integrity for account change evidence, independently of today's active files."""

from copy import deepcopy
from datetime import timedelta

import pytest
from test_account_editions import PRE, START, visit
from test_psb_balance import state as state

from app import account_archive as archive
from app import account_editions as ed
from app import store

EMPTY = dict(alerts=0, documents=0, banks=0, published=0, waiting=0, effective=0)
COUNTS = dict(alerts=3, documents=2, banks=1, published=1, waiting=1, effective=1)


@pytest.fixture
def ledger(state):
    s = store.defaults(state)
    for n, when in enumerate(
        [PRE, START, START + timedelta(hours=1), START + timedelta(hours=2)]
    ):
        c = visit(s, when)
        if n == 1:
            c["files"][1]["parseFailure"] = "failed"
        ed.collect(s, "psb", c)
        s["check_history"].append(c)
    assert len(s["notifications"]) == 3
    return s


def test_recovery_ignores_unrelated_documents_and_activity_after_visit(ledger):
    assert archive.verify(ledger) == COUNTS
    copy = deepcopy(ledger)
    for d in copy["docs"]:
        d.update(active=False, last=(START + timedelta(days=4)).isoformat())
    copy["notifications"].insert(0, dict(kind="site.revised"))
    copy["notifications"].reverse()
    copy["docs"].append(dict(id="other", bank="delo", url="https://example.invalid"))
    copy["check_history"].append(dict(key="other", captureId="elsewhere"))
    prior = deepcopy(copy)
    assert archive.verify(copy) == COUNTS and copy == prior


def test_no_messages_is_zero_evidence_and_no_document_ids():
    assert archive.verify({}) == EMPTY


def test_failed_visit_requires_its_own_receipt_without_reconstructing_old_numbers(
    ledger,
):
    failed = ledger["notifications"][1]
    state = dict(notifications=[failed], check_history=[ledger["check_history"][1]])
    assert archive.verify(state) == dict(EMPTY, banks=1, alerts=1, waiting=1)
    state["check_history"].clear()
    with pytest.raises(ValueError):
        archive.verify(state)


@pytest.mark.parametrize(
    "fault",
    [
        "lost_old",
        "lost_new",
        "more_than_one",
        "date",
        "source",
        "unknown",
        "same",
        "missing",
        "time",
        "receipt",
        "id",
        "kind",
        "duplicate_notices",
        "duplicate_runs",
        "history",
        "stamp",
        "missing_attempts",
        "history_visit",
        "actor",
        "url",
        "scope",
        "phase",
        "phase_repeat",
        "later_first",
        "bad_basis",
        "new_basis",
        "hash",
        "visit_order",
        "no_attempt",
        "after_cutover",
        "waiting_rates",
        "new_bank",
        "future",
        "changed_text",
        "drawing",
        "broken_layer",
        "file_kind",
    ],
)
def test_receipts_and_original_evidence_are_both_necessary(ledger, fault):
    note = ledger["notifications"][0]
    alert = ledger["notifications"][-1]
    basis = note["basis"]
    book = ledger["docs"][0]
    runs = ledger["check_history"]
    run = runs[2]
    if fault == "lost_old":
        ledger["docs"].pop(0)
    if fault == "lost_new":
        ledger["docs"].pop()
    if fault == "more_than_one":
        ledger["docs"].append(book)
    if fault == "date":
        book["date"] = (START + timedelta(days=1)).isoformat()
    if fault == "source":
        book["source"] = "https://example.invalid"
    if fault == "unknown":
        book["bank"] = "delo"
    if fault == "same":
        book["id"] = ledger["docs"][1]["id"]
    if fault == "missing":
        book.pop("url")
    if fault == "time":
        note["date"] = runs[0]["date"]
    if fault == "receipt":
        run["files"][0]["id"] = "replayed"
    if fault == "id":
        note["id"] = "savings:fake"
    if fault == "kind":
        note["kind"] = "document.revised"
    if fault == "duplicate_notices":
        ledger["notifications"].append(note)
    if fault == "duplicate_runs":
        runs.append(run)
    if fault == "history":
        runs.pop(0)
    if fault == "stamp":
        runs[1]["date"] = runs[2]["date"]
    if fault == "missing_attempts":
        runs[1]["attempts"] = []
    if fault == "history_visit":
        run["key"] = "other"
    if fault == "actor":
        note["scope"] = "personal"
    if fault == "url":
        book["url"] = "https://example.invalid"
    if fault == "scope":
        run["attempts"][0]["segment"] = "ИП"
    if fault == "phase":
        alert["phase"] = "effective"
    if fault == "phase_repeat":
        note["phase"] = "published"
        note["date"] = alert["date"]
        note["id"] = ed.edition_id(note)
    if fault == "later_first":
        ledger["notifications"] = [note]
        note["date"] = run["date"] = (START + timedelta(days=1)).isoformat()
        note["id"] = ed.edition_id(note)
    if fault == "bad_basis":
        basis["values"][0][0][0] = "7"
    if fault == "new_basis":
        basis["values"][0][0][0] = "7"
        note["id"] = ed.edition_id(note)
    if fault == "hash":
        basis["hashes"][0] = "6" * 64
        note["id"] = ed.edition_id(note)
    if fault == "visit_order":
        runs.reverse()
    if fault == "no_attempt":
        run["files"].pop()
    if fault == "after_cutover":
        run["files"][1]["observed"] = None
    if fault == "waiting_rates":
        wait = ledger["notifications"][1]
        wait["basis"] = basis
        wait["id"] = ed.edition_id(wait)
    if fault == "new_bank":
        note["bank"] = "unknown"
    if fault == "future":
        run["date"] = (START + timedelta(minutes=1)).isoformat()
    if fault == "changed_text":
        book.update(textKey="9" * 64)
    if fault == "drawing":
        (store.ROOT / "files" / (book["hash"] + ".docx")).write_bytes(b"damaged")
    if fault == "broken_layer":
        book["contentHash"] = "0" * 64
    if fault == "file_kind":
        book["kind"] = "pdf"
    with pytest.raises(ValueError, match=archive.MESSAGE):
        archive.verify(ledger)


class Result:
    def __init__(self, record):
        self.record = record

    def fetchone(self):
        return (self.record,)


class Database:
    def __init__(self, rows, readonly=True):
        self.rows = rows
        self.queries = []
        self.readonly = readonly

    def execute(self, sql, params=None):
        if params is None:
            assert sql == "SHOW transaction_read_only"
            return Result("on" if self.readonly else "off")
        self.queries.append((sql, params))
        return [(v,) for v in self.rows if v["captureId"] in params[0]]


def test_readonly_query_in_journal_order_uses_only_required_captures(ledger):
    db = Database(ledger.pop("check_history"))
    assert archive.restored(db, ledger) == COUNTS
    [(sql, (visits,))] = db.queries
    assert "ORDER BY position" in sql and "ANY(%s)" in sql
    assert set(visits) == {n["visit"] for n in ledger["notifications"]}
    assert all(key not in sql for key in visits)
    assert archive.restored(db, {}) == EMPTY
    assert len(db.queries) == 1
    with pytest.raises(ValueError):
        archive.restored(Database([], False), ledger)
