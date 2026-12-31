"""Read only the monitoring state of the active assignment version."""

import json


def active(c, study, lease):
    row = c.one(
        """SELECT a.spec,a.baseline FROM assignment_steps s
           JOIN research r ON r.id=s.study
           JOIN assignment_runs h ON h.id=s.run
           JOIN assignments a ON a.id=h.task AND a.version=h.version
           WHERE s.study=? AND r.lease=? AND r.status='running' AND h.status='running'""",
        (study, lease),
    )
    if not row:
        return {}, {}
    condition = json.loads(row["spec"]).get("condition") or {}
    baseline = json.loads(row["baseline"]) if row["baseline"] else {}
    return condition, baseline
