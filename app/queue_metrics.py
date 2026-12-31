"""Anonymous progress and cost inputs for the dashboard, not the extraction worker."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class QueueMetrics:
    # Only the image/text flags survive. Their order preserves the existing
    # floating point estimate including amounts on a rounding boundary.
    flags: bytes
    stalled: int
    fragments: int
    groups: int
    grouped: int
    retries: int
    ready_images: int
    ready_priority: int

    def __len__(self):
        return len(self.flags)

    def stages(self):
        """Counts of units sent to the extractor, distinct from review decisions."""
        ready = len(self) - self.stalled
        return dict(
            first=ready - self.retries,
            retry=self.retries,
            stalled=self.stalled,
            ready=ready,
            pictures=self.ready_images,
            text=ready - self.ready_images,
            priority=self.ready_priority,
        )

    def budget(self, average):
        return dict(
            remainingPages=len(self),
            stalled=self.stalled,
            estimate=round(
                sum(0.45 if image else (average or 0.18) for image in self.flags), 2
            ),
            fragments=self.fragments,
            groups=self.groups,
            groupRows=self.grouped,
        )


def summarize(items):
    if isinstance(items, QueueMetrics):
        return items
    flags = bytearray()
    fragments = set()
    stalled = groups = grouped = 0
    retries = pictures = priority = 0
    for item in items:
        flags.append(bool(item["image"]))
        attempts = item.get("attempts", 0)
        if attempts >= 3:
            stalled += 1
        else:
            retries += attempts > 0
            pictures += bool(item["image"])
            priority += bool(item.get("focus"))
        parts = item.get("parts")
        if parts:
            groups += 1
            grouped += len(parts)
            fragments.update((item["doc"], part[0]) for part in parts)
        else:
            fragments.add((item["doc"], item["index"]))
    return QueueMetrics(
        bytes(flags),
        stalled,
        len(fragments),
        groups,
        grouped,
        retries,
        pictures,
        priority,
    )
