"""Exercise all 24 public site-package rows and scoped watch drafts on calibration HTML."""

import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import (
    official_pages,
    page_alerts,
    research_tools,
    site_answers,
    site_history,
    site_packages,
    store,
)

from . import editions, release, site_replay
from .site_replay import require

WHEN = datetime.fromisoformat("2026-12-31T09:00:00+03:00")
BANKS = {"raif": "Райффайзенбанка", "tochka": "Точки", "tbank": "Т-Банка"}
SERVICES = {
    "raif": (
        "обслуживание",
        "обслуживание",
        "рублёвые платежи",
        "переводы через СБП",
        "снятие наличных",
        "выпуск карты",
        "пополнение счёта",
        "обслуживание",
    ),
    "tochka": (
        "переводы физлицам",
        "платежи юрлицам",
        "снятие наличных",
        "пополнение наличными",
    ),
    "tbank": (
        "переводы ИП себе на дебетовую карту",
        "переводы ИП себе на кредитную карту",
        "снятие наличных",
        "платежи в другие банки по номеру счёта",
    )
    * 3,
}


def ask(state, question, when):
    require(research_tools.wants_packages(question))
    banks = research_tools.banks_for(question, research_tools.sources.BANKS)
    reply = site_answers.answer(state, question, banks, research_tools.banks_for, when)
    query = research_tools.Read(tool="sites", question=question, product="rko")
    require(research_tools.package_request(query, query.product))
    report = research_tools.package_report(query, state, now=when)
    if not reply["refs"]:
        require(
            report["gaps"]
            and not report["items"]
            and report["summary"] == reply["text"]
        )
    else:
        [ref] = reply["refs"]
        require(
            not report["gaps"]
            and report["count"]
            and report["count"] == len(report["items"])
        )
        require(report["count"] == len(reply["text"].split("\n\n")) - 2)
        for item in report["items"]:
            require(
                item["kind"] == "site"
                and item["page"] == ref["page"]
                and item["packagePlan"] == ref["plan"]
            )
            require(item["title"] + "\n" + item["text"] in reply["text"])
    return reply


def visit(state, bank, profile, at):
    stamp = at.isoformat()
    capture = store.uid()
    pages = official_pages.merge(state, bank, [profile], stamp, capture)
    require(len(pages) == 1)
    report = dict(
        date=stamp,
        captureId=capture,
        pageIds=pages,
        attempts=[dict(url=profile["url"], kind="page", state="ok")],
    )
    state["checks"][bank] = report
    state.setdefault("notifications", []).extend(page_alerts.revisions(state, report))
    return pages[0]


def run(folder):
    count = 0
    package_count = 0
    for (bank, url), panel in site_packages.PANELS.items():
        digest = site_replay.EXAMPLES[bank][0]
        require(digest in release.known_editions())
        raw = editions.original(folder.resolve(), digest)
        page = official_pages.sample(raw.decode(), dict(kind="page", url=url), url)
        require(page and page["hash"] in release.known_editions())
        rows = site_packages.published(bank, page, page["text"])
        require(len(rows) == len(panel.cells))
        with (
            TemporaryDirectory(prefix="radar-site-question-") as tmp,
            patch.object(store, "ROOT", Path(tmp)),
        ):
            state = store.defaults({})
            base = visit(state, bank, page, WHEN)
            require(not state["notifications"])
            body = page["text"].splitlines()
            drafts = []
            plans = {}
            for row, service in zip(rows, SERVICES[bank], strict=True):
                plan = row["plan"]
                place = f"на сайте {BANKS[bank]} по пакету «{plan}»?"
                if plan not in plans:
                    result = ask(state, "Какие условия РКО " + place, WHEN)
                    require(result.get("watch", {}).get("query") == plan)
                    require([r["page"] for r in result["refs"]] == [base])
                    plans[plan] = result
                    package_count += 1
                require(site_answers.quote(row) in plans[plan]["text"])
                q = "Сколько стоит " + service + " " + place
                reply = ask(state, q, WHEN)
                require([r["page"] for r in reply["refs"]] == [base])
                require(reply["refs"][0]["plan"] == plan)
                require(
                    [r for r in rows if site_answers.quote(r) in reply["text"]] == [row]
                )
                watch = reply["watch"]
                require(
                    watch["banks"] == [bank]
                    and watch["products"] == ["rko"]
                    and watch["sources"] == ["sites"]
                )
                require(watch["query"] == plan + " · " + row["service"])
                late = ask(state, q, WHEN + timedelta(days=1))
                require(
                    not late["refs"]
                    and not late.get("watch")
                    and "суток" in late["text"]
                )
                pos = row["line"] - 1
                body[pos] = site_packages.NUM.sub("8", body[pos], count=1)
                count += 1
                drafts.append((q, watch["query"]))
            altered = "\n".join(body)
            changed = dict(
                page, text=altered, hash=hashlib.sha256(altered.encode()).hexdigest()
            )
            later = WHEN + timedelta(hours=1)
            updated = visit(state, bank, changed, later)
            require(updated != base and len(state["notifications"]) == 1)
            for q, phrase in drafts:
                archive = site_history.site_changes(
                    state, banks={bank}, product="rko", query=phrase
                )
                [change] = archive["siteChanges"]
                require(
                    change["page"] == updated
                    and phrase in change["title"]
                    and "Ещё" not in change["body"]
                )
                current = ask(state, q, later)
                require([r["page"] for r in current["refs"]] == [updated])
            require(not state["docs"] and not state["history"] and not state["news"])
    return dict(
        purpose="tuning",
        packages=package_count,
        rows=count,
        expired=count,
        watch_matches=count,
        research_matches=package_count + 3 * count,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(run(parser.parse_args().folder)))
