"""Report an extraction pass separately from downloads, prices and paid API calls."""

from dataclasses import dataclass


@dataclass(slots=True)
class Pass:
    # The number of parts can increase while work is proceeding. Do not
    # infer the number completed by subtracting two queue lengths.
    before: int
    completed: int = 0
    incomplete: int = 0
    divided: int = 0
    retries: int = 0
    deferred: int = 0
    obsolete: int = 0
    proposed: int = 0
    approved: int = 0
    stop: str = ""

    def record(self, *, current, divided, error, attempts, incomplete, added):
        """Called on the single writer only, after the underlying commit."""
        if not current:
            self.obsolete += 1
        elif divided:
            self.divided += 1
        elif error:
            if attempts + 1 >= 3:
                self.deferred += 1
            else:
                self.retries += 1
        elif incomplete:
            self.incomplete += 1
        else:
            self.completed += 1
        self.proposed += len(added)
        self.approved += sum(bool(row.get("approved")) for row in added)

    def summary(self, queue, limit, *, portraits=False):
        handled = (
            self.completed
            + self.divided
            + self.incomplete
            + self.retries
            + self.deferred
            + self.obsolete
        )
        remaining = len(queue)
        waiting = sum(t.get("attempts", 0) >= 3 for t in queue)
        if not self.before and not handled and not remaining:
            reason = "empty"
        elif limit is not None and limit <= 0:
            reason = "off"
        elif self.stop in {"day", "budget", "disabled", "errors"}:
            reason = self.stop
        elif self.incomplete:
            reason = "incomplete"
        elif not remaining:
            reason = "finished"
        elif waiting == remaining:
            reason = "errors"
        elif portraits:
            reason = "scope"
        elif limit is not None and handled >= limit:
            reason = "batch"
        else:
            reason = "pending"
        return dict(
            before=self.before,
            after=remaining,
            held=waiting,
            handled=handled,
            completed=self.completed,
            incomplete=self.incomplete,
            divided=self.divided,
            retries=self.retries,
            deferred=self.deferred,
            obsolete=self.obsolete,
            added=self.proposed,
            approved=self.approved,
            reason=reason,
        )
