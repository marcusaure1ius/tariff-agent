"""Verify historical account comparisons in a read-only recovery.

A calendar notice records a pair of editions. Today's active versions cannot
stand in for either of the documents that the original visit checked.
"""

from collections import Counter

from . import account_editions as ed
from . import observations, store

ORDER = {"published": 1, "waiting": 2, "effective": 3}
MESSAGE = "Не удалось подтвердить историю редакций накопительных счетов"


def check(ok):
    if not ok:
        raise ValueError(MESSAGE)


def events(notes):
    seen = set()
    visits = {}
    for n in notes:
        if n.get("kind") != ed.KIND:
            check(not str(n.get("id", "")).startswith("savings:"))
            continue
        check(ed.project(n))
        visit = n["visit"]
        phase = (n["bank"], n["start"], n["phase"])
        check(
            phase not in seen
            and isinstance(visit, str)
            and visit
            and visit not in visits
        )
        visits[visit] = n
        seen.add(phase)
    return visits


def compare(bank, n, run, by_id):
    basis = n["basis"]
    old, next_id = basis["docs"]
    materials = []
    for key, sha, link in zip(
        (old, next_id), basis["hashes"], ed.PAIRS[bank], strict=True
    ):
        doc = by_id[key]
        check(doc["bank"] == bank and doc["hash"] == sha and doc["url"] == link)
        check(doc.get("source", link) == link)
        (receipt,) = [f for f in run["files"] if f.get("url") == link]
        first = observations.instant(doc.get("first") or doc.get("date"))
        verified = observations.instant(receipt["observed"])
        check(first and verified and first <= verified)
        # A retained document can be superseded or visited again after the event.
        # Reconstruct only its activity at that time, keeping its original text,
        # identifier, content, source, version and matching receipt unchanged.
        materials.append(dict(doc, active=True, last=receipt["observed"]))
    result = ed.read_pair(
        bank, run, materials, observations.instant(run["date"]).astimezone(store.TZ)
    )
    check(result == basis)


def verify(state, visits=None):
    try:
        notes = events(state.get("notifications", []))
        docs = state.get("docs", [])
        targets = {
            key
            for row in notes.values()
            if row["basis"]
            for key in row["basis"]["docs"]
        }
        by_id = {}
        for d in docs:
            key = d.get("id")
            if key in targets:
                check(key not in by_id)
                by_id[key] = d
        check(set(by_id) == targets)
        runs = state.get("check_history", []) if visits is None else visits
        resolved = set()
        phases = {}
        counts = Counter()
        for run in runs:
            visit = run.get("captureId")
            if visit not in notes:
                continue
            check(visit not in resolved)
            note = notes[visit]
            bank = note["bank"]
            phase = note["phase"]
            check(run["key"] == bank and run["date"] == note["date"])
            at = observations.instant(run["date"])
            check(
                any(
                    a.get("url") in ed.PAIRS[bank]
                    and a.get("channel") == "tariffs"
                    and not a.get("region")
                    and not a.get("segment")
                    and a.get("state") in {"ok", "error", "parse_error"}
                    for a in run["attempts"]
                )
            )
            if bank in phases:
                prior, stamp = phases[bank]
                check(ORDER[prior] < ORDER[phase] and stamp < at)
            elif phase != "published":
                check(at.astimezone(store.TZ).date() == ed.START[bank])
            if phase == "waiting":
                check(note["basis"] is None)
            else:
                compare(bank, note, run, by_id)
            phases[bank] = (phase, at)
            counts[phase] += 1
            resolved.add(visit)
        check(len(resolved) == len(notes))
        return dict(
            alerts=len(notes),
            documents=len(by_id),
            banks=len(phases),
            **{k: counts[k] for k in ORDER},
        )
    except ed.INVALID:
        raise ValueError(MESSAGE) from None


def restored(connection, state):
    """Fetch only the visits named by comparison alerts, in original journal order."""
    try:
        check(connection.execute("SHOW transaction_read_only").fetchone()[0] == "on")
        keys = list(events(state.get("notifications", [])))
        visits = (
            [
                r[0]
                for r in connection.execute(
                    """SELECT payload FROM radar_journal
                   WHERE collection='check_history' AND payload->>'captureId' = ANY(%s)
                   ORDER BY position""",
                    (keys,),
                )
            ]
            if keys
            else []
        )
        return verify(state, visits=visits)
    except ed.INVALID:
        raise ValueError(MESSAGE) from None
