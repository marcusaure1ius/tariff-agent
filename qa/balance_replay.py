"""Replay nine previously used public inputs. No downloads, accounts or scoring."""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import (
    balance_answers,
    bspb_rules,
    official_pages,
    research_tools,
    sources,
    store,
)
from qa import editions, release
from qa.placement_public import add_document

AT = datetime.fromisoformat("2026-12-30T19:00:00+03:00")
TOCHKA = "46d0daed63ca1ab9187c62ba292665556692d6a427127dc4e900562746423893"
BANKS = dict(sber=2, raif=1, tbank=1, bspb=4, tochka=1)


def require(ok):
    if not ok:
        raise ValueError("Проверьте воспроизведение условий копилок")


def inputs():
    rows = json.loads(Path(__file__).with_name("placement_examples.json").read_bytes())
    selected = [
        r
        for r in rows
        if r["bank"] in BANKS and "tax" in sources.placement_topics(r["bank"], r["url"])
    ]
    selected.append(
        dict(bank="tochka", url=sources.PLACEMENTS["tochka"]["tax"], sha256=TOCHKA)
    )
    require(
        len(selected) == len({r["sha256"] for r in selected}) == sum(BANKS.values())
    )
    require({r["sha256"] for r in selected} <= release.known_editions())
    return selected


def fixture(folders, rows, at):
    data = store.defaults({})
    stamp = at.isoformat()
    for r in rows:
        bank, url, sha = r["bank"], r["url"], r["sha256"]
        folder = next((p for p in folders if (p / sha).is_file()), None)
        raw = editions.original(folder, sha)
        check = data["checks"].setdefault(
            bank,
            dict(
                date=stamp,
                key=bank,
                attempts=[],
                pageIds=[],
                files=[],
                captureId=store.uid(),
            ),
        )
        role = check["captureId"]
        if raw[:4] == b"%PDF" or r.get("kind") == "docx":
            fmt = "docx" if r.get("kind") == "docx" else "pdf"
            check["files"].append(
                add_document(data, bank, role, url, raw, stamp, expected=fmt)
            )
            kind = "file"
        else:
            kind = "terms" if url == bspb_rules.REGISTER else "page"
            pg = official_pages.sample(raw.decode(), dict(url=url, kind=kind), url)
            require(pg)
            check["pageIds"].extend(official_pages.merge(data, bank, [pg], stamp, role))
        check["attempts"].append(
            dict(channel="tariffs", kind=kind, state="ok", at=stamp, url=url)
        )
    return data


def run(folders):
    rows = inputs()
    with TemporaryDirectory() as root, patch.object(store, "ROOT", Path(root)):
        data = fixture(folders, rows, AT)
        checked = 0

        def ask(bank, query, at=AT, count=None):
            nonlocal checked
            require(research_tools.balance_target(query) == (bank, "tax"))
            text, refs = balance_answers.answer(data, bank, "tax", query, at)
            require(len(refs) == (count if count is not None else BANKS[bank]))
            if refs:
                require(
                    {r["url"] for r in refs}
                    == {r["url"] for r in rows if r["bank"] == bank}
                )
                require("30.12.2026, 19:00 МСК" in text)
            checked += 1
            return text

        part = "7 716,05 ₽"
        for bank in BANKS:
            name = "налоговая копилка " + sources.BANKS[bank][0]
            plain = ask(bank, "Как работает " + name + "?")
            share = (
                "Сколько отложит "
                + name
                + " при отчислениях 6,25% с выручки 123 456,78 ₽?"
            )
            answer = ask(bank, share)
            require(part not in plain and "6,25% годовых" not in answer)
            if bank == "tochka":
                require("суммы и сроки" in answer and part not in answer)
            else:
                require(part in answer and "Размер налога" in answer)
                require(
                    part
                    not in ask(
                        bank, share.replace("при отчислениях", "при УСН"), count=0
                    )
                )
                require(
                    part not in ask(bank, share.replace("выручки", "возврата"), count=0)
                )
            if bank == "sber":
                require(
                    all(
                        t in answer
                        for t in (
                            "сборнику с 10.04.2026",
                            "7% годовых",
                            "входящий остаток",
                            "минимум за день",
                        )
                    )
                )
                require("Минимальная доля" in ask(bank, share.replace("6,25%", "0,5%")))
            if bank in ("tbank", "raif"):
                require("не подтверждена" in answer and "годовых" not in answer)
            if bank == "bspb":
                require(
                    "05.11.2026" in plain
                    and "Дата начала действия шкалы на сайте не указана" in plain
                )
            later = ask(bank, share, AT + timedelta(days=5), count=0)
            require(part not in later and "годовых" not in later)

        bands = ("не начисляются", "2% годовых", "3% годовых", "не начисляются")
        for i, edge in enumerate((100000, 500000, 2000000)):
            for offset, marker in enumerate((bands[i], "на границе", bands[i + 1]), -1):
                amount = (
                    str(edge - 1) + ",99"
                    if offset < 0
                    else str(edge) + (",01" if offset > 0 else "")
                )
                text = ask(
                    "bspb",
                    f"Какая ставка по налоговой копилке БСПБ при минимальном остатке {amount} ₽?",
                )
                require(marker in text)
                if offset == 0:
                    require("годовых" not in text)
        return dict(
            inputs=len(rows),
            banks=len(BANKS),
            questions=checked,
            transfers=4,
            boundaryCases=9,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", type=Path, nargs="+")
    print(json.dumps(run(parser.parse_args().directories), ensure_ascii=False))
