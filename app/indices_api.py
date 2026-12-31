"""UI and agent adapter to the same immutable point-in-time comparison."""

from fastapi import APIRouter

from . import indices, profiles, regions, snapshots, store
from . import rko_history as history
from . import tariff_bundles as bundles

router = APIRouter(prefix="/api/indices", tags=["Индексы стоимости РКО"])


@router.get("")
def catalogue():
    calendar = snapshots.read(history.CALENDAR).get(history.CALENDAR, {})
    return dict(
        days=sorted(calendar),
        today=store.now()[:10],
        presets=list(profiles.presets()),
        regions=sorted(set(regions.REGISTRATION).union(history.RAIF)),
        labels=bundles.LABELS,
    )


@router.post("")
def evaluate(query: indices.Query):
    stamp = store.now()
    current = stamp[:10]
    state = snapshots.read(history.CALENDAR, history.OFFERS, "profile_days")
    live = (
        query.start.isoformat() <= current <= query.end.isoformat()
        and current not in state.get(history.CALENDAR, {})
    )
    if live:
        # Only today's point may be calculated on demand. No old quote is backfilled.
        state = snapshots.read(
            history.CALENDAR,
            history.OFFERS,
            "profile_days",
            "official_pages",
            *snapshots.TARIFFS,
        )
        if current not in state.get(history.CALENDAR, {}):
            history.record(state, stamp)
            # This is a preview computed for this request, not a saved observation.
            # Keep the dates of the source documents. A second client must not
            # get a different observation time simply because it ran later.
            state[history.CALENDAR][current]["observed"] = None
        else:
            live = False
    return dict(indices.analysis(state, query), preview=current if live else "")
