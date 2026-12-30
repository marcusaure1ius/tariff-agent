"""PostgreSQL read shapes. Keep every observation used for a warning, in order."""

# A later press release cannot repair a missing tariff file. Preserve even
# checks with no matching attempts because document_warning stops at the
# edition date. Keep capture and file receipts with attempts for dated offers.
# Full logs remain available to the source archive.
HISTORY = """
      WHEN collection = 'check_history' THEN (
        SELECT coalesce(jsonb_agg(
          jsonb_strip_nulls(jsonb_build_object('key', c->'key', 'date', c->'date'))
          || jsonb_build_object('attempts', jsonb_path_query_array(
            c, '$.attempts[*] ? (!(exists (@.channel)) || (@.channel != "news" && @.channel != "catalog"))'
          ))
          || CASE WHEN c ? 'captureId' THEN jsonb_build_object('captureId', c->'captureId') ELSE '{}'::jsonb END
          || CASE WHEN c ? 'files' THEN jsonb_build_object('files', c->'files') ELSE '{}'::jsonb END
          ORDER BY pos), '[]'::jsonb)
        FROM jsonb_array_elements(payload) WITH ORDINALITY AS checks(c, pos)
      )
"""
FACTS = "CASE " + HISTORY + " ELSE payload END"

# Earlier digests contribute only the cutoff time to cadence.timeline.
DESK = (
    "CASE "
    + HISTORY
    + """
      WHEN collection = 'digests' THEN (
        SELECT coalesce(jsonb_agg(
          CASE WHEN pos = 1 THEN d ELSE jsonb_build_object(
            'day', d->'day', 'created', d->'created', 'cutoff', d->'cutoff'
          ) END ORDER BY pos), '[]'::jsonb)
        FROM jsonb_array_elements(payload) WITH ORDINALITY AS days(d, pos)
        WHERE pos = 1 OR d ? 'cutoff'
      )
      ELSE payload
    END
"""
)

# The inbox and the archive never need frozen rankings, prices, old alerts
# or coverage snapshots. Return the fields each view actually renders.
INBOX = """
    CASE WHEN collection = 'digests' THEN (
      SELECT coalesce(jsonb_agg(jsonb_build_object(
        'day', d->'day', 'created', coalesce(d->'created', d->'day'),
        'partial', d->'partial', 'history', coalesce(d->'history','[]'::jsonb),
        'future', coalesce(d->'future','[]'::jsonb),
        'news', coalesce(d->'news','[]'::jsonb)
      ) ORDER BY pos), '[]'::jsonb)
      FROM jsonb_array_elements(payload) WITH ORDINALITY AS days(d, pos)
    ) ELSE payload END
"""

ARCHIVE = """
    CASE WHEN collection = 'digests' THEN (
      SELECT coalesce(jsonb_agg(jsonb_build_object(
        'created', d->'created', 'revision', d->'revision', 'day', d->'day',
        'attention', coalesce(d->'attention','[]'::jsonb),
        'history', coalesce(d->'history','[]'::jsonb),
        'news', coalesce(d->'news','[]'::jsonb)
      ) ORDER BY pos), '[]'::jsonb)
      FROM jsonb_array_elements(payload) WITH ORDINALITY AS days(d, pos)
    ) ELSE payload END
"""
