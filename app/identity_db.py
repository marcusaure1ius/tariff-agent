"""Private application tables. Never serialize principals into a shared Radar snapshot."""

import json
import sqlite3
from contextlib import contextmanager

from psycopg import sql
from psycopg.rows import dict_row

from . import db

PRIVATE_SCHEMA = "radar_access"
SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY, login TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
    created BIGINT NOT NULL, settings TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS credentials (
    account TEXT NOT NULL REFERENCES accounts(id), provider TEXT NOT NULL,
    subject TEXT NOT NULL, verifier TEXT, PRIMARY KEY(provider,subject),
    UNIQUE(account,provider)
);
CREATE TABLE IF NOT EXISTS teams (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS membership (
    team TEXT NOT NULL REFERENCES teams(id), account TEXT NOT NULL REFERENCES accounts(id),
    role TEXT NOT NULL CHECK(role IN ('lead','editor','observer')), PRIMARY KEY(team,account)
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id),
    created BIGINT NOT NULL, expires BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS session_account ON sessions(account);
CREATE TABLE IF NOT EXISTS invitations (
    id TEXT PRIMARY KEY, digest TEXT NOT NULL UNIQUE,
    team TEXT NOT NULL REFERENCES teams(id), role TEXT NOT NULL CHECK(role IN ('lead','editor','observer')),
    issuer TEXT NOT NULL REFERENCES accounts(id), created BIGINT NOT NULL, expires BIGINT NOT NULL,
    claimed_by TEXT REFERENCES accounts(id), revoked BIGINT
);
CREATE TABLE IF NOT EXISTS trail (
    id TEXT PRIMARY KEY, at BIGINT NOT NULL, actor TEXT NOT NULL REFERENCES accounts(id),
    event TEXT NOT NULL, subject TEXT NOT NULL, team TEXT, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_runtime (
    id INTEGER PRIMARY KEY CHECK(id=1), revision TEXT NOT NULL, endpoint TEXT NOT NULL,
    model TEXT NOT NULL, secret TEXT NOT NULL, daily BIGINT NOT NULL,
    enabled INTEGER NOT NULL, verified INTEGER NOT NULL,
    updated BIGINT NOT NULL, changed_by TEXT NOT NULL REFERENCES accounts(id)
);
CREATE TABLE IF NOT EXISTS model_usage (
    id TEXT PRIMARY KEY, day TEXT NOT NULL, revision TEXT NOT NULL,
    scope TEXT NOT NULL, created BIGINT NOT NULL, reserved BIGINT NOT NULL,
    charged BIGINT, result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS model_usage_day ON model_usage(day);
CREATE TABLE IF NOT EXISTS book_skills (
    id TEXT PRIMARY KEY, team TEXT NOT NULL REFERENCES teams(id),
    bank TEXT NOT NULL, name TEXT NOT NULL, expected TEXT NOT NULL, sample TEXT NOT NULL,
    active INTEGER, disabled INTEGER NOT NULL DEFAULT 0, changed BIGINT NOT NULL,
    UNIQUE(team,bank,name)
);
CREATE TABLE IF NOT EXISTS skill_editions (
    skill TEXT NOT NULL REFERENCES book_skills(id), edition INTEGER NOT NULL,
    rule TEXT NOT NULL, trial TEXT NOT NULL, base INTEGER, actor TEXT NOT NULL REFERENCES accounts(id),
    created BIGINT NOT NULL, accepted BIGINT, PRIMARY KEY(skill,edition)
);
CREATE TABLE IF NOT EXISTS skill_replays (
    skill TEXT NOT NULL, edition INTEGER NOT NULL, reference INTEGER NOT NULL,
    replay TEXT NOT NULL, checked BIGINT NOT NULL, actor TEXT NOT NULL REFERENCES accounts(id),
    PRIMARY KEY(skill,edition,reference),
    FOREIGN KEY(skill,edition) REFERENCES skill_editions(skill,edition),
    FOREIGN KEY(skill,reference) REFERENCES skill_editions(skill,edition)
);
CREATE TABLE IF NOT EXISTS skill_memory (
    skill TEXT NOT NULL, edition INTEGER NOT NULL, stamp TEXT NOT NULL, location TEXT NOT NULL,
    readings INTEGER NOT NULL, at BIGINT NOT NULL, PRIMARY KEY(skill,edition,stamp),
    FOREIGN KEY(skill,edition) REFERENCES skill_editions(skill,edition)
);
CREATE TABLE IF NOT EXISTS agent_links (
    id TEXT PRIMARY KEY, team TEXT NOT NULL REFERENCES teams(id), name TEXT NOT NULL,
    kind TEXT NOT NULL, secret TEXT NOT NULL, creator TEXT NOT NULL REFERENCES accounts(id),
    created BIGINT NOT NULL, revoked BIGINT
);
CREATE TABLE IF NOT EXISTS research (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(id),
    team TEXT REFERENCES teams(id), origin TEXT UNIQUE, created BIGINT NOT NULL,
    updated BIGINT NOT NULL, status TEXT NOT NULL, lease TEXT, expires BIGINT,
    args TEXT NOT NULL, progress TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS research_ready ON research(status,expires,updated);
CREATE INDEX IF NOT EXISTS research_owner ON research(owner,created);
CREATE TABLE IF NOT EXISTS team_capabilities (
    team TEXT PRIMARY KEY REFERENCES teams(id),
    browser INTEGER NOT NULL, model INTEGER NOT NULL,
    changed BIGINT NOT NULL, revision TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS team_research_created ON research(team,created);
CREATE TABLE IF NOT EXISTS shared_reports (
    id TEXT PRIMARY KEY, team TEXT NOT NULL REFERENCES teams(id),
    run TEXT NOT NULL REFERENCES research(id), title TEXT NOT NULL,
    author TEXT NOT NULL REFERENCES accounts(id), created BIGINT NOT NULL, revoked BIGINT
);
CREATE UNIQUE INDEX IF NOT EXISTS shared_reports_active ON shared_reports(run,team) WHERE revoked IS NULL;
CREATE INDEX IF NOT EXISTS team_reports ON shared_reports(team,created);
CREATE TABLE IF NOT EXISTS research_outputs (
    run TEXT NOT NULL REFERENCES research(id), step INTEGER NOT NULL, tool TEXT NOT NULL,
    collected BIGINT NOT NULL, evidence TEXT NOT NULL,
    PRIMARY KEY(run,step), UNIQUE(run,tool)
);
CREATE TABLE IF NOT EXISTS inbox_receipts (
    account TEXT NOT NULL REFERENCES accounts(id), event TEXT NOT NULL, stamp BIGINT NOT NULL,
    PRIMARY KEY(account,event)
);
CREATE TABLE IF NOT EXISTS comparison_groups (
    id TEXT PRIMARY KEY, creator TEXT NOT NULL REFERENCES accounts(id), team TEXT REFERENCES teams(id),
    name TEXT NOT NULL, normalized TEXT NOT NULL, banks TEXT NOT NULL,
    version INTEGER NOT NULL, updated BIGINT NOT NULL, archived INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS unique_private_group ON comparison_groups(creator,normalized)
    WHERE team IS NULL AND archived=0;
CREATE UNIQUE INDEX IF NOT EXISTS unique_team_group ON comparison_groups(team,normalized)
    WHERE team IS NOT NULL AND archived=0;
CREATE TABLE IF NOT EXISTS comparison_group_versions (
    id TEXT NOT NULL REFERENCES comparison_groups(id), version INTEGER NOT NULL,
    actor TEXT NOT NULL REFERENCES accounts(id), updated BIGINT NOT NULL, name TEXT NOT NULL,
    banks TEXT NOT NULL, archived INTEGER NOT NULL,
    PRIMARY KEY(id,version)
);
CREATE TABLE IF NOT EXISTS assignments (
    id TEXT PRIMARY KEY, creator TEXT NOT NULL REFERENCES accounts(id), team TEXT REFERENCES teams(id),
    origin TEXT UNIQUE, created BIGINT NOT NULL, updated BIGINT NOT NULL,
    version INTEGER NOT NULL, spec TEXT NOT NULL, status TEXT NOT NULL, next_at BIGINT,
    baseline TEXT, problem TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS assignments_due ON assignments(status,next_at);
CREATE INDEX IF NOT EXISTS assignments_workspace ON assignments(team,creator,updated);
CREATE TABLE IF NOT EXISTS assignment_versions (
    task TEXT NOT NULL REFERENCES assignments(id), version INTEGER NOT NULL, actor TEXT NOT NULL REFERENCES accounts(id),
    created BIGINT NOT NULL, action TEXT NOT NULL, spec TEXT NOT NULL, PRIMARY KEY(task,version)
);
CREATE TABLE IF NOT EXISTS assignment_runs (
    id TEXT PRIMARY KEY, task TEXT NOT NULL REFERENCES assignments(id), version INTEGER NOT NULL,
    planned BIGINT NOT NULL, started BIGINT NOT NULL, finished BIGINT, status TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '', alert INTEGER NOT NULL DEFAULT 0, observation TEXT,
    UNIQUE(task,version,planned), FOREIGN KEY(task,version) REFERENCES assignment_versions(task,version)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_assignment ON assignment_runs(task) WHERE status='running';
CREATE INDEX IF NOT EXISTS assignment_timeline ON assignment_runs(task,started);
CREATE INDEX IF NOT EXISTS inbox_results ON assignment_runs(finished) WHERE alert=1;
CREATE TABLE IF NOT EXISTS assignment_steps (
    run TEXT NOT NULL REFERENCES assignment_runs(id), study TEXT NOT NULL UNIQUE REFERENCES research(id),
    product TEXT NOT NULL, PRIMARY KEY(run,product)
);
CREATE TABLE IF NOT EXISTS api_clients (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES accounts(id),
    label TEXT NOT NULL, audience TEXT NOT NULL CHECK(audience IN ('data','agent','mcp')),
    digest TEXT NOT NULL UNIQUE, created BIGINT NOT NULL, expires BIGINT NOT NULL,
    revoked BIGINT
);
CREATE INDEX IF NOT EXISTS client_owner ON api_clients(owner,created);
CREATE TABLE IF NOT EXISTS api_responses (
    id TEXT PRIMARY KEY, client TEXT NOT NULL REFERENCES api_clients(id),
    owner TEXT NOT NULL REFERENCES accounts(id), run TEXT REFERENCES research(id),
    request_key TEXT, request_fingerprint TEXT NOT NULL,
    created BIGINT NOT NULL, expires BIGINT NOT NULL,
    options TEXT NOT NULL, snapshot TEXT, UNIQUE(client,request_key)
);
CREATE INDEX IF NOT EXISTS response_expiry ON api_responses(expires);
CREATE TABLE IF NOT EXISTS migration_archive (
    id TEXT PRIMARY KEY, at BIGINT NOT NULL, payload TEXT NOT NULL
);
"""


class Query:
    def __init__(self, connection, pg):
        self.connection = connection
        self.pg = pg

    def run(self, statement, values=()):
        sql = statement.replace("?", "%s") if self.pg else statement
        return self.connection.execute(sql, values)

    def one(self, statement, values=()):
        row = self.run(statement, values).fetchone()
        return dict(row) if row is not None else None

    def all(self, statement, values=()):
        return [dict(r) for r in self.run(statement, values)]


@contextmanager
def connect(*, write=False, create=False):
    if db.url():
        with db.connect() as pg:
            pg.row_factory = dict_row
            if write or create:
                pg.execute("SELECT pg_advisory_xact_lock(80361858)")
            schema = sql.Identifier(PRIVATE_SCHEMA)
            if create:
                pg.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(schema))
                pg.execute(
                    sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(schema)
                )
            pg.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
            yield Query(pg, True)
        return
    directory = db.path() / "private"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / "access.sqlite3"
    local = sqlite3.connect(path, timeout=8)
    try:
        path.chmod(0o600)
        local.row_factory = sqlite3.Row
        local.execute("PRAGMA foreign_keys=ON")
        with local:
            local.execute("BEGIN IMMEDIATE" if write or create else "BEGIN")
            yield Query(local, False)
    finally:
        local.close()


def initialize():
    with connect(write=True, create=True) as c:
        for statement in SCHEMA.split(";"):
            if statement.strip():
                c.run(statement)
        for key, name in (("rko", "РКО"), ("savings", "Накопления для бизнеса")):
            c.run(
                "INSERT INTO teams(id,name,name_key) VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",
                (key, name, name.casefold()),
            )


def settings(user, update=None):
    with connect(write=update is not None) as c:
        row = c.one("SELECT settings FROM accounts WHERE id=? AND active=1", (user,))
        if not row:
            raise PermissionError("Учётная запись отключена")
        data = json.loads(row["settings"])
        if update:
            update(data)
            c.run(
                "UPDATE accounts SET settings=? WHERE id=?",
                (json.dumps(data, ensure_ascii=False, allow_nan=False), user),
            )
        return data
