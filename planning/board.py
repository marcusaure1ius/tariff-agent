"""Local development board. Only the CLI writes data. Browser endpoints are read-only."""

import argparse
import json
import re
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
DATA = HERE / "board.json"
CACHE = HERE / ".cache" / "github.json"
STATES = ("todo", "ready", "doing", "review", "done")
LOCAL_SECTIONS = ("technical", "monitoring", "deployment", "reviews", "stageSpace")


def now():
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def read(file=DATA):
    return json.loads(file.read_text(encoding="utf-8"))


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    tmp.replace(path)


def validate(data):
    rows = {t["id"]: t for t in data["tasks"]}
    releases = {r["version"]: i for i, r in enumerate(data["releases"])}
    if len(rows) != len(data["tasks"]) or len(releases) != len(data["releases"]):
        raise ValueError("Повтор идентификатора или версии")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", data["repo"]):
        raise ValueError("Неверный адрес репозитория")
    checked = set()

    def visit(key, path=()):
        if key in checked:
            return
        if key in path:
            raise ValueError("Цикл " + " → ".join((*path, key)))
        if key not in rows:
            raise ValueError("Нет задачи " + key)
        row = rows[key]
        if not re.fullmatch(r"[A-Z]+-[0-9]{3,}", key) or row["status"] not in STATES:
            raise ValueError("Неверная задача " + key)
        if (
            not row["title"]
            or not row["criteria"]
            or row["epic"] not in data["epics"]
            or row["version"] not in releases
        ):
            raise ValueError("Не заполнена карточка " + key)
        if row["status"] == "done" and (not row["evidence"].strip() or row["blocker"]):
            raise ValueError(key + " требует подтверждения и устранения блокировок")
        for dep in row["requires"]:
            visit(dep, (*path, key))
            if releases[rows[dep]["version"]] > releases[row["version"]]:
                raise ValueError(key + " зависит от будущей версии")
            if row["status"] == "done" and rows[dep]["status"] != "done":
                raise ValueError(key + " зависит от незавершённой " + dep)
        checked.add(key)

    for key in rows:
        visit(key)
    return rows


def update(data, key, status, note, block=""):
    rows = validate(data)
    item = rows[key]
    if status == "done" and not note.strip():
        raise ValueError("Приложите подтверждение")
    if status == item["status"] and item.get("blocker") == block and not note:
        return
    stamp = now()
    item.update(
        status=status,
        updated=stamp,
        blocker=block,
        evidence=note if status == "done" else "",
    )
    data["events"].insert(0, dict(at=stamp, id=key, status=status, note=note or block))
    data["asOf"] = stamp
    for row in rows.values():
        if row["status"] in ("todo", "ready"):
            row["status"] = (
                "ready"
                if all(rows[s]["status"] == "done" for s in row["requires"])
                else "todo"
            )
    validate(data)


def current():
    d = read()
    validate(d)
    d["github"] = read(CACHE) if CACHE.exists() else {}
    return d


def technical_state(snapshot):
    local_state("technical", snapshot)


def local_state(name, snapshot):
    if name not in LOCAL_SECTIONS:
        raise ValueError("Неизвестный раздел доски")
    # Stored alongside the local GitHub snapshot. No test logs or credentials
    # are included. The read-only HTTP server needs no repository access.
    import fcntl

    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with CACHE.with_suffix(".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cached = read(CACHE) if CACHE.exists() else {}
        cached[name] = snapshot
        write(CACHE, cached)
        render()


def html(d):
    template = (HERE / "template.html").read_text()
    template = template.replace("/*STYLE*/", (HERE / "board.css").read_text())
    template = template.replace("/*CLIENT*/", (HERE / "board.js").read_text())
    return template.replace(
        "/*SNAPSHOT*/", json.dumps(d, ensure_ascii=False).replace("<", "\\u003c")
    )


def render():
    doc = html(current())
    tmp = HERE / "index.tmp"
    tmp.write_text(doc, encoding="utf-8")
    tmp.replace(HERE / "index.html")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if self.headers.get("Host") not in (
            "127.0.0.1:" + str(self.server.server_port),
            "localhost:" + str(self.server.server_port),
        ):
            return self.send_error(403)
        try:
            if url.path in ("/", "/index.html"):
                content = html(current()).encode()
                kind = "text/html"
            elif url.path == "/board.json":
                content = json.dumps(current(), ensure_ascii=False).encode()
                kind = "application/json"
            else:
                return self.send_error(404)
        except (KeyError, ValueError, OSError) as exc:
            self.send_error(409, "Board unavailable", str(exc))
            return
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    sub.add_parser("check")
    host = sub.add_parser("serve")
    host.add_argument("--port", type=int, default=8740)
    change = sub.add_parser("set")
    change.add_argument("id")
    change.add_argument("status", choices=STATES)
    change.add_argument("note", nargs="?", default="")
    change.add_argument("--block", default="")
    args = parser.parse_args()
    data = read()
    validate(data)
    if args.cmd == "set":
        update(data, args.id, args.status, args.note, args.block)
        write(DATA, data)
    if args.cmd == "check":
        print(len(data["tasks"]), "задач, все зависимости проверены")
        return
    render()
    if args.cmd == "serve":
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as srv:
            print(f"Локальная панель http://127.0.0.1:{srv.server_port}", flush=True)
            srv.serve_forever()


if __name__ == "__main__":
    main()
