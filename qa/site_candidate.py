"""Re-read the three public RKO examples offline, separately from release scoring."""

import argparse
import hashlib
import json
import re
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from app import official_pages, site_packages

from . import editions, quality, release, site_replay
from .site_replay import require

# Ordered numeric transcriptions from the public development pages. A digest
# covers line and slot, plan, service, value and unit. None of the expected
# records or the application state are passed to the candidate.
TRANSCRIPTS = {
    "raif": [11, "cf356bca22575e271027fc5a7998a639f37c9facc0d35a6fac3445241de3333e"],
    "tochka": [11, "5c40f1c8d63a8312507c41639bb71813541019330c990fe9f0782e9c0ad13c4c"],
    "tbank": [36, "489656b250c8e5ef351b1d09609b90b80b3ced014c3350d58fab75a71dab7871"],
}


def signature(facts):
    fields = [[f.anchor, f.plan, f.service, str(f.number), f.unit] for f in facts]
    return hashlib.sha256(
        json.dumps(fields, separators=(",", ":")).encode()
    ).hexdigest()


def check_source(facts, lines):
    require(len({f.anchor for f in facts}) == len(facts))
    for f in facts:
        require(not f.auto and f.start is f.end is None and not f.region)
        require(f.segment == ("ИП" if f.service == "own" else ""))
        loc = re.fullmatch(
            r"На сайте банка · строка ([1-9]\d*) · число ([1-9]\d*)", f.anchor
        )
        require(loc and int(loc[1]) <= len(lines))
        line = lines[int(loc[1]) - 1]
        require(line in f.condition.split(" · "))


def run(folder):
    cases = []
    allowed = release.known_editions()
    lines = {}
    with TemporaryDirectory(prefix="radar-rko-site-") as scratch:
        directory = Path(scratch).resolve()
        for bank, url in site_packages.PANELS:
            digest, _ = site_replay.EXAMPLES[bank]
            require(digest in allowed)
            raw = editions.original(folder.resolve(), digest)
            page = official_pages.sample(raw.decode(), dict(kind="page", url=url), url)
            require(page and page["hash"] in allowed)
            lines[bank] = page["text"].splitlines()
            (directory / digest).write_bytes(raw)
            ref = quality.Source(
                url=url,
                digest=digest,
                format="html",
                locator="*",
                region="",
                segment="",
                observed="2026-12-31",
            )
            for label, owner, product in (
                ("source", bank, "rko"),
                ("foreign", "sber", "rko"),
                ("product", bank, "savings"),
            ):
                cases.append(
                    quality.Observation(
                        id=f"{bank}-{label}",
                        bank=owner,
                        kind="terms",
                        product=product,
                        materials=[ref],
                    )
                )
        records = [x.model_dump(mode="json") for x in cases]
        dataset = hashlib.sha256(
            json.dumps(records, sort_keys=True).encode()
        ).hexdigest()
        nonce = secrets.token_hex(32)
        batch = quality.Predictions.model_validate(
            release.execute(
                dict(inputs=records, dataset=dataset, nonce=nonce), directory
            )
        )
    require(
        batch.dataset == dataset
        and batch.nonce == nonce
        and batch.revision == release.git("rev-parse", "HEAD")
    )
    require(list(batch.results) == [c.id for c in cases])
    counts = {}
    for c in cases:
        result = batch.results[c.id]
        result.check_kind(c.kind)
        if not c.id.endswith("-source"):
            require(not result.facts)
            continue
        facts = result.facts
        check_source(facts, lines[c.bank])
        size, signature_expected = TRANSCRIPTS[c.bank]
        require(len(facts) == size and signature(facts) == signature_expected)
        counts[c.bank] = len(facts)
    require(counts.keys() == TRANSCRIPTS.keys())
    return dict(purpose="tuning", questions=len(cases), numbers=counts, automatic=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(run(parser.parse_args().folder)))
