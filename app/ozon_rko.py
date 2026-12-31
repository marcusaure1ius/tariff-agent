"""The December Ozon reissue kept the reviewed RKO pages unchanged.

The current receipt is mandatory for the new publication. Historical quotes
continue to live in rko_history, independently of today's availability.
"""

from . import observations, ozon_terms, placement_data, store
from .placement_original import original
from .source_map import OZON_BOOK

REISSUE = ozon_terms.DOCUMENT[0]


def available(state, doc, day):
    try:
        now = observations.instant(store.now())
        if (
            day != now.astimezone(store.TZ).date().isoformat()
            or day < ozon_terms.PUBLISHED.isoformat()
            or doc.get("referenceOnly")
            or doc.get("duplicateOf")
            or doc.get("detached")
            or not doc.get("active")
            or doc.get("hash") != REISSUE
            or not doc.get("id")
            or doc.get("bank") != "ozon"
            or doc.get("url") != OZON_BOOK
            or observations.instant(doc["date"]).astimezone(store.TZ).date()
            < ozon_terms.PUBLISHED
        ):
            return False
        check = state["checks"]["ozon"]
        if check.get("key") != "ozon" or observations.instant(check["date"]) > now:
            return False
        view = {"docs": [doc], "checks": {"ozon": check}}
        (book,) = placement_data.prepare(view, banks=["ozon"]).files
        return bool(
            book.current_at(OZON_BOOK, now)
            and original(book, "ozon", OZON_BOOK, check, ozon_terms.DOCUMENT)
            and not observations.document_warning(state, doc)
        )
    except (
        AttributeError,
        IndexError,
        KeyError,
        OSError,
        OverflowError,
        TypeError,
        ValueError,
    ):
        return False
