"""Read only the journal fields each view uses. No array aggregates."""

from .journal import HISTORY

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
