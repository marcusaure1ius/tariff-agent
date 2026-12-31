"""Associate one strict test restoration and one reversible collector change with a build."""

import argparse
import hashlib
import json
import re

from qa import receipts, release
from qa.quality import unique

DIGEST = re.compile(r"[a-f0-9]{64}")
ARTIFACT = re.compile("sha256:" + DIGEST.pattern)
SUITES = {"collector_rollback", "db_restore"}


def one(log, pattern):
    matches = re.findall("^" + pattern + "$", log, re.M)
    if len(matches) != 1:
        raise ValueError("Недостаточно доказательств восстановления")
    return matches[0]


def validate(rev, before, log, roll):
    image, backup, revision = one(
        log,
        r"test_recovery (sha256:[a-f0-9]{64}) (stage-recovery-[0-9]{8}T[0-9]{6}Z) ([a-f0-9]{12})",
    )
    history = one(log, r"history_sha256 ([0-9a-f]{64}) OK")
    if (
        not re.fullmatch("[a-f0-9]{40}", rev)
        or rev[:12] != revision
        or before["revision"] != revision
        or before["backup"] != backup
        or before.get("history_version") != 2
        or roll.get("history_version") != 2
        or before["history_sha256"] != history
        or before["bytes"] <= 0
    ):
        raise ValueError("Копия, история и сборка не совпадают")
    web = one(
        log,
        r"web_history_v2 editions (\d{1,9}) texts (\d{1,9}) series (\d{1,9}) alerts (\d{1,9})",
    )
    editions, texts, series, alerts = map(int, web)
    if not (
        bool(editions) == bool(texts) == bool(series)
        and max(texts, series) <= editions
        and alerts <= editions - series
    ):
        raise ValueError("Счётчики истории страниц не согласованы")
    account = one(
        log,
        r"account_history_v1 alerts (\d{1,9}) documents (\d{1,9}) banks (\d{1,9}) published (\d{1,9}) waiting (\d{1,9}) effective (\d{1,9})",
    )
    notices, books, banks, published, waiting, effective = map(int, account)
    if not (
        max(published, waiting, effective) <= banks <= notices
        and notices == published + waiting + effective
        and 2 * max(published, effective, banks - waiting)
        <= books
        <= 2 * (published + effective)
    ):
        raise ValueError("Счётчики редакций накопительных счетов не согласованы")
    one(log, r"verified_role_rules 6")
    one(log, r"journal_checks [1-9]\d* digests [1-9]\d* verified_permissions 6")
    one(log, r"verified_progress_permissions 3")
    one(log, r"restored_members [1-9]\d* restored_bytes [1-9]\d*")
    one(log, r"research \d+ tasks \d+")
    articles = one(log, r"news_rows (\d+) verified_permissions 6")
    docs, originals, events, news, days = one(
        log,
        r"documents ([1-9]\d*) originals ([1-9]\d*) events ([1-9]\d*) news (\d+) index_days ([1-9]\d*)",
    )
    if books > int(docs):
        raise ValueError("Счётчики редакций накопительных счетов не согласованы")
    if news != articles:
        raise ValueError("Число публикаций в базе и в приложении различается")
    for day, rate, price in (
        ("2026-12-31", "1.8", "540"),
        ("2027-01-01", "1.9", "590"),
    ):
        one(log, re.escape(f"F31 {day} {rate} OK"))
        one(log, re.escape(f"F7 {day} {price} OK"))
    seconds = one(log, r"verified_seconds (\d+(?:\.\d+)?)")
    one(log, r"temporary_recovery_stopped [a-f0-9]{24}")
    if not log.rstrip().endswith("strict_recovery_ok") or float(seconds) <= 0:
        raise ValueError("Нужен завершённый прогон с проверкой истории, индексов и цен")
    previous = roll["previous"]
    if (
        roll["revision"] != revision
        or previous == revision
        or not re.fullmatch("[a-f0-9]{12}", previous)
        or len(roll["images"]) != 2
        or roll["images"][0] != image
        or roll["images"][1] == image
        or not ARTIFACT.fullmatch(roll["images"][1])
        or roll["restored"] is not True
        or roll["unchanged_services"] != 6
        or roll["history_sha256"] != history
        or type(roll["seconds"]) not in (float, int)
        or not 0 < roll["seconds"] < 3600
    ):
        raise ValueError("Не подтверждено восстановление сборщика с той же историей")
    case = receipts.result
    return {
        "db_restore": [
            case(
                f"Восстановлено {docs} документов, {originals} оригиналов, {events} изменений, {news} публикаций. Дней индекса · {days}"
            ),
            case(
                f"Страницы банков · редакций {editions}, текстов {texts}, цепочек {series}, сообщений {alerts}"
                if editions
                else "В копии отсутствуют редакции страниц банков"
            ),
            case(
                f"Накопительные счета · банков {banks}, документов {books}, публикаций {published}, предупреждений {waiting}, сверок {effective}"
                if notices
                else "В копии нет уведомлений о смене редакций накопительных счетов"
            ),
            case(
                "Сверены история, шесть правил доступа к таблицам и три права на поля хода сбора"
            ),
            case(
                "БСПБ · ставки и цены до и после смены года с подтверждением оригиналов"
            ),
            case(f"Проверки завершились за {seconds} с. Временная база остановлена"),
        ],
        "collector_rollback": [
            case(f"Изолированный сборщик · {revision} → {previous} → {revision}"),
            case(
                "Два разных образа. Проверены версия процесса, доступ к тестовой БД и активность сборщика"
            ),
            case("Шесть соседних сервисов и хеш истории не изменились"),
        ],
    }


def load_file(file):
    if file.is_symlink() or file.stat().st_size > 1000000:
        raise ValueError("Неожиданный файл отчёта")
    return file.read_bytes()


def collect(folder):
    rev = receipts.clean_revision()
    short = rev[:12]
    base = folder / rev / "checks"
    receipts.write_reports(
        base,
        rev,
        {s: [receipts.result("Ожидается проверка", "fail")] for s in SUITES},
        "test_ops",
    )
    data = [
        load_file(folder / f"{stem}-{short}.{suffix}")
        for stem, suffix in [
            ("snapshot", "txt"),
            ("recovery", "log"),
            ("rollback", "json"),
        ]
    ]
    before, log, rollback = data
    reports = validate(
        rev,
        json.loads(before, object_pairs_hook=unique),
        log.decode(),
        json.loads(rollback, object_pairs_hook=unique),
    )
    if rev != receipts.clean_revision():
        raise ValueError("За время проверки версия изменилась")
    origin = dict(
        mode="test_ops", sources=[hashlib.sha256(x).hexdigest() for x in data]
    )
    receipts.write_reports(base, rev, reports, origin)
    for name in sorted(reports):
        print(name, len(reports[name]), release.checks(base)[name]["outcome"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.parse_args()
    collect(receipts.ROOT / ".local" / "reports")
