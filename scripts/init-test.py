"""Owner-only migration of radar_test. Used inside a one-off Compose container."""

import os

from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from app import db, store


def provision():
    target = conninfo_to_dict(db.url())
    if (
        os.getenv("RADAR_ENV") != "test"
        or target.get("host") != "radar-test-db"
        or target.get("dbname") != "radar_test"
    ):
        raise RuntimeError("Only the separate test database may be provisioned")
    store.initialize()
    with db.connect() as c:
        for name, variable in (
            ("radar_capture", "TEST_CAPTURE_PASSWORD"),
            ("radar_reader", "TEST_AGENT_DB_PASSWORD"),
        ):
            if not c.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (name,)
            ).fetchone():
                c.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(name), sql.Literal(os.environ[variable])
                    )
                )
        c.execute("""
            REVOKE CREATE ON SCHEMA public FROM PUBLIC;
            GRANT USAGE ON SCHEMA public TO radar_capture, radar_reader;
            GRANT SELECT ON capture_requests,capture_blobs,capture_results,capture_attempts TO radar_capture;
            GRANT INSERT ON capture_blobs,capture_results,capture_attempts TO radar_capture;
            GRANT UPDATE(finished_at,error,progress) ON capture_attempts TO radar_capture;
            GRANT USAGE,SELECT ON SEQUENCE capture_attempts_id_seq TO radar_capture;
            GRANT SELECT ON radar,radar_journal,radar_news,fragments,concepts,spend TO radar_reader;
        """)
    print("Test storage ready")


if __name__ == "__main__":
    provision()
