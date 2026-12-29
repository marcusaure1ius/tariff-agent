"""Local validation snapshots for same-address comparison. No production access."""

import argparse
import json
import os
import re
from datetime import date
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

from app import db, store
from app.sources import feeds, inventory, registry
from qa.compare_ops import export


def manifest(state, build):
    if not re.fullmatch("[0-9a-f]{7,40}", build):
        raise ValueError("Укажите SHA версии реестра")
    profiles = {k: inventory(state, k) for k in registry(state)}
    profiles.update({k: [dict(url=u, kind="rss")] for k, u in feeds(state).items()})
    return dict(build=build, profiles=profiles)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--registry", metavar="SHA")
    action.add_argument("--export-day", type=date.fromisoformat)
    args = parser.parse_args()
    if args.registry:
        data = manifest({}, args.registry)
    else:
        if (
            os.getenv("RADAR_ENV") != "test"
            or not db.url()
            or conninfo_to_dict(db.url()).get("dbname")
            not in {"radar_test", "radar_ci"}
        ):
            raise RuntimeError("Экспорт доступен только на тесте")
        data = export(store.load("jobs", "check_history"), args.export_day.isoformat())
    os.umask(0o077)
    args.path.parent.mkdir(parents=True, exist_ok=True)
    with args.path.open("x", encoding="utf8") as out:
        json.dump(data, out, ensure_ascii=False)


if __name__ == "__main__":
    main()
