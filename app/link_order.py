"""Order additional page visits only. A hint about a topic is never tariff evidence."""

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

# Inspect the path and the link's own caption, not host names, query strings,
# fragments or the text of the referring page.
TOPIC = re.compile(
    r"(?:^|[\W_])(?:тариф|рко\b|рко_|сборник|комисси|депозит|вклад|овернайт|накопительн|копилк"
    r"|налогов\w*\s+(?:резерв|сч[её]т)|размещени\w*\s+(?:средств|денег)"
    r"|обслуживани[яе]\s+сч[её]т|процент\w*\s+на\s+остаток|подписк"
    r"|tarif|rko(?:\b|_)|moneybox|deposit|nakopit|overnight|vklad|kopilk)",
    re.I,
)


def pertinent(kind, url, caption):
    if kind not in ("terms", "product"):
        return False
    return kind == "terms" or bool(
        TOPIC.search(caption) or TOPIC.search(unquote(urlsplit(url).path))
    )


@dataclass
class Plan:
    entries: list[tuple[str, str]]
    candidates: set[str]
    promoted: set[str]

    def summary(self, requested):
        """A real transport attempt counts even if it failed; a deferral does not."""
        return dict(
            candidates=len(self.candidates),
            requested=len(self.candidates & requested),
            promoted=len(self.promoted & requested),
        )


def order(pages, registered, pending, budget):
    """Keep the roster and at least half of the extra slots in FIFO order.

    The caller builds pages in registration order followed by the trusted,
    filtered pending URLs. Skip a URL promoted into the registry. Rediscovered
    links go to the *tail* of the next batch so they cannot hog the priority
    share. The order of all remaining URLs is stable.
    """
    waiting = {u: i for i, (kind, u, _) in enumerate(pending) if kind != "file"}
    if len(registered) >= budget:
        # If even the roster fills the batch, rotate the entire queue exactly
        # as before. Even a one-page budget has to make forward progress.
        def rotation(item):
            url, kind = item
            if url in waiting:
                return (0, waiting[url])
            return (1, kind not in ("terms", "press"))

        return Plan(sorted(pages.items(), key=rotation), set(), set())

    fixed = [u for u in pages if u in registered]
    extra = [u for u in pages if u not in registered]
    captions = {u: title for kind, u, title in pending if kind != "file"}
    candidates = {u for u in extra if pertinent(pages[u], u, captions.get(u, ""))}
    slots = budget - len(fixed)
    keep = slots - slots // 2
    first, rest = extra[:keep], extra[keep:]
    # Missing a bank's new list of fees behind hundreds of product links
    # defeats monitoring. Give each kind a turn when at least two slots
    # remain. Rank only within the priority share. Leave the tail untouched.
    allowance = slots // 2
    relevant = [u for u in rest if u in candidates]
    heads = {}
    for u in relevant:
        heads.setdefault(pages[u], u)
    reserved = [heads[k] for k in ("terms", "product") if k in heads]
    chosen = list(dict.fromkeys([*reserved, *relevant]))[:allowance]
    selected = set(chosen)
    queue = fixed + first + chosen + [u for u in rest if u not in selected]
    return Plan(
        [(u, pages[u]) for u in queue],
        candidates,
        selected.difference(extra[:slots]),
    )
