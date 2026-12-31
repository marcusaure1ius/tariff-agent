"""Read only the journal fields each view uses. No array aggregates."""

from . import read_cache
from .journal import HISTORY

# A cache hit and an empty registry both yield ordinal zero. The client
# distinguishes the two by the version from this same snapshot.
BOOKS = f"""
SELECT 'docs', coalesce(part.pos, 0)::text || ':' || r.rev, part.book
FROM (
    SELECT {read_cache.VERSION} AS rev, payload FROM radar WHERE collection='docs'
) AS r
LEFT JOIN LATERAL jsonb_array_elements(
    CASE WHEN r.rev IS DISTINCT FROM %s THEN r.payload END
) WITH ORDINALITY AS part(book, pos) ON true
"""

LATEST = (
    "position = (SELECT max(position) FROM radar_journal WHERE collection='digests')"
)
DESK = f"""
  CASE WHEN {LATEST} THEN payload ELSE jsonb_build_object(
     'day', payload->'day', 'created', payload->'created', 'cutoff', payload->'cutoff'
  ) END
"""
INBOX = """
  jsonb_build_object(
    'day', payload->'day', 'created', coalesce(payload->'created', payload->'day'),
    'partial', payload->'partial', 'history', coalesce(payload->'history','[]'::jsonb),
    'future', coalesce(payload->'future','[]'::jsonb),
    'news', coalesce(payload->'news','[]'::jsonb)
  )
"""
ARCHIVE = """
  jsonb_build_object(
    'created', payload->'created', 'revision', payload->'revision', 'day', payload->'day',
    'attention', coalesce(payload->'attention','[]'::jsonb),
    'history', coalesce(payload->'history','[]'::jsonb),
    'news', coalesce(payload->'news','[]'::jsonb)
  )
"""


# A successful download of another file cannot clear a previous failure.
# Fetch at most the last relevant attempt per active calculator document.
# The journal is read in the same statement, outside the document cache.
PRICE_HISTORY = """
  SELECT 'check_history', recent.position::text,
    jsonb_build_object(
      'key', book->'bank', 'date', recent.stamp,
      'attempts', jsonb_agg(recent.attempt ORDER BY recent.ord)
    )
  FROM radar r
  CROSS JOIN LATERAL jsonb_array_elements(
    CASE WHEN r.collection='docs' THEN r.payload ELSE '[]'::jsonb END
  ) AS docs(book)
  CROSS JOIN LATERAL (
    SELECT j.position, j.payload->'date' AS stamp, hit.attempt, hit.ord
    FROM radar_journal j
    CROSS JOIN LATERAL (
      SELECT attempt, ord
      FROM jsonb_array_elements(j.payload->'attempts') WITH ORDINALITY AS attempts(attempt,ord)
      WHERE coalesce(attempt->>'channel','tariffs')='tariffs'
        AND split_part(attempt->>'url','#',1)=split_part(book->>'url','#',1)
        AND attempt->>'state' IN ('ok','error','parse_error')
        AND (nullif(book#>>'{profile,region}','') IS NULL OR nullif(attempt->>'region','') IS NULL
             OR attempt->>'region'=book#>>'{profile,region}')
        AND (nullif(book#>>'{profile,segment}','') IS NULL OR nullif(attempt->>'segment','') IS NULL
             OR attempt->>'segment'=book#>>'{profile,segment}')
      ORDER BY ord DESC LIMIT 1
    ) AS hit
    WHERE j.collection='check_history' AND j.payload->>'key'=book->>'bank'
      AND j.payload->>'date'>=coalesce(book->>'date','')
    ORDER BY j.position DESC LIMIT 1
  ) AS recent
  WHERE r.collection='docs' AND book->'active'='true'::jsonb
    AND (book->>'bank'='vtb' OR book->>'hash'=ANY(%s))
    AND nullif(book->>'url','') IS NOT NULL
  GROUP BY recent.position, book->'bank', recent.stamp
"""


def journal_queries(collections, *, queue_counts, facts, digest_view):
    """One snapshot with the main collections, even when a writer is active."""
    digests = {None: "payload", "inbox": INBOX, "archive": ARCHIVE}[digest_view]
    tail = ""
    if "news" in collections:
        tail += " UNION ALL SELECT 'news',position::text,payload FROM radar_news"
    if "check_history" in collections:
        checks = HISTORY if queue_counts or facts else "payload"
        tail += f" UNION ALL SELECT collection, position::text, {checks} FROM radar_journal WHERE collection='check_history'"
    if "digests" in collections:
        if queue_counts:
            digests = DESK
        tail += f" UNION ALL SELECT collection, position::text, {digests} FROM radar_journal WHERE collection='digests'"
        if queue_counts:
            tail += f" AND ({LATEST} OR payload ? 'cutoff')"
    return tail
