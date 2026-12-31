"""Small changes to a long feed. All operations run under the store writer lock.

The aggregator needs the first 500 headlines, matching links and copies of
revised stories. Other records contribute only their sort key and position.
Classification and date repairs operate on exact links, never on near matches.
"""

from . import market_watch, news_storage, publications

HEADLINES = 500


def order(item):
    return publications.order(item.get("date"), item.get("undated"))


def select(conn, urls, merge):
    """Return affected positions and the untouched part of the ordering."""

    def identifier(url):
        # Legacy imports may mark a copy with true instead of a canonical link.
        if isinstance(url, str) and url:
            return market_watch.identifier({"url": url})
        return None

    matching = {identifier(url) for url in urls} if merge else set(urls)
    matching.discard(None)
    selected, others = [], []
    with conn.cursor() as cursor:
        query = """SELECT position, payload->>'date', payload->'undated'='true'::jsonb,
                   payload->>'url',payload->>'duplicate'
                   FROM radar_news ORDER BY position"""
        for i, (pos, date, undated, url, duplicate) in enumerate(cursor.stream(query)):
            needed = (
                (
                    i < HEADLINES
                    or identifier(url) in matching
                    or (duplicate and identifier(duplicate) in matching)
                )
                if merge
                else url in matching
            )
            if needed:
                selected.append(pos)
            else:
                others.append((*publications.order(date, undated), -pos))
    return selected, others


def relocate(conn, edits, moves):
    """Avoid sending an entire archive to Python on an exhausted ordinal gap."""
    if moves:
        # Stage only unchanged rows that must move. Reading all old positions
        # before the delete avoids cycles and primary key collisions. Both
        # tables revert together on any error, including a failed COPY.
        conn.execute(
            """CREATE TEMP TABLE radar_news_moves ON COMMIT DROP AS
               SELECT m.target AS position,n.payload FROM radar_news n
               JOIN unnest(%s::bigint[], %s::bigint[]) AS m(source,target)
               ON n.position=m.source""",
            (list(moves), list(moves.values())),
        )
    replaced = [p for p in edits if p < news_storage.MAX] + list(moves)
    if replaced:
        removed = conn.execute(
            "DELETE FROM radar_news WHERE position=ANY(%s)", (replaced,)
        )
        if removed.rowcount != len(replaced):
            raise RuntimeError("Archive changed during an edit")
    if moves:
        copied = conn.execute(
            "INSERT INTO radar_news SELECT position,payload FROM pg_temp.radar_news_moves"
        )
        if copied.rowcount != len(moves):
            raise RuntimeError("Incomplete article relocation")
        conn.execute("DROP TABLE pg_temp.radar_news_moves")
    if edits:
        with (
            conn.cursor() as cursor,
            cursor.copy("COPY radar_news(position,payload) FROM STDIN") as stream,
        ):
            for target, payload in edits.values():
                stream.write_row((target, news_storage.encode(payload)))


def edit(conn, change, urls, *, merge=False, reorder=False):
    ordered = merge or reorder
    if ordered:
        positions, others = select(conn, urls, merge)
        predicate = "position=ANY(%s::bigint[])"
    else:
        positions, others = list(set(urls)), []
        predicate = "payload->>'url'=ANY(%s::text[])"
    records = conn.execute(
        "SELECT position,payload FROM radar_news WHERE "
        + predicate
        + " ORDER BY position",
        (positions,),
    ).fetchall()
    original = {id(item): pos for pos, item in records}
    versions = {
        pos: (order(item), news_storage.signature(item)) for pos, item in records
    }
    items = [item for _, item in records]
    result = change(items)
    ids = {id(item) for item in items}
    if (
        len(ids) != len(items)
        or not original.keys() <= ids
        or (not merge and len(items) != len(records))
    ):
        raise ValueError("News updates may not delete or replace an entry")

    updated = {}
    moved_dates = set()
    for index, item in enumerate(items):
        pos = original.get(id(item), news_storage.MAX + index)
        date = order(item)
        if pos not in versions or news_storage.signature(item) != versions[pos][1]:
            updated[pos] = item
        if pos not in versions or date != versions[pos][0]:
            moved_dates.add(pos)
        if ordered:
            # The normal list sort is stable. Existing positions break ties
            # before appended stories with the same publication time.
            others.append((*date, -pos))

    if not ordered:
        if moved_dates:
            raise ValueError("A label change cannot move a publication")
        relocate(conn, {pos: (pos, item) for pos, item in updated.items()}, {})
        return result

    others.sort(reverse=True)
    kept = []
    for i, (_, _, neg) in enumerate(others):
        pos = -neg
        if pos not in moved_dates and (not kept or pos > kept[-1][1]):
            kept.append((i, pos))
    targets = news_storage.spread(len(others), kept)
    edits, moves = {}, {}
    for (_, _, neg), target in zip(others, targets, strict=True):
        pos = -neg
        if pos in updated:
            edits[pos] = (target, updated[pos])
        elif target != pos:
            moves[pos] = target
    relocate(conn, edits, moves)
    return result
