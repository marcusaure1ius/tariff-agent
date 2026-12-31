"""The test recovery check must not leak data or mask missing history."""

import hashlib
import io
import json
import subprocess

import pytest

from qa import journal_continuity as audit


def news(pos, url="https://example.invalid/news", **fields):
    raw = json.dumps(dict(url=url, **fields), ensure_ascii=False)
    return f"{pos}\t".encode() + raw.encode().replace(b"\\", b"\\\\") + b"\n"


def archive(table, raw):
    header = f"COPY public.{table} ({audit.TABLES[table]}) FROM stdin;\n".encode()
    return b"SET statement_timeout = 0;\n" + header + raw + b"\\.\n\n-- end\n"


def batch(data, checks=None, *, old=False):
    result = {}
    if checks is None:
        checks = b'check_history\t2\t{"run": 1}\ndigests\t1\t{}\n'
    for tab, raw in [("radar_journal", checks), ("radar_news", data)]:
        result.update(audit.rows(archive(tab, raw) if old else raw, tab, old))
    return result


def test_old_records_match_despite_reordering_and_new_observations():
    one = news(7, title='Тестовая \tстрока\nс "кавычками" и \\', observed="once")
    two = news(9, url="https://example.invalid/second", label="private")
    old = batch(two + one, old=True)
    after = batch(
        one
        + news(
            12,
            url="https://example.invalid/second",
            label="private",
            pressCard=True,
            title="headline",
            privateField=True,
        )
        + news(13, url="https://example.invalid/added"),
        b'digests\t1\t{}\ncheck_history\t2\t{"run": 1}\ncheck_history\t3\t{}\n',
    )
    out = audit.compare(old, after)
    assert out["news"] == dict(
        prior=2,
        now=3,
        intact=1,
        matched=1,
        urlsMatched=2,
        samePosition=1,
        compared=2,
        revised=1,
        changed={"title": 1, "pressCard": 1, "other": 1},
    )
    assert out["check_history"]["now"] == 2
    assert all(
        k not in json.dumps(out) for k in ("example.invalid", "private", "headline")
    )


def test_ambiguous_moves_and_different_urls_are_not_exact_matches():
    old = batch(news(1) + news(2) + news(3, url="gone"))
    after = batch(news(12) + news(16) + news(3, url="other"))
    result = audit.compare(old, after)["news"]
    assert (result["urlsMatched"], result["compared"], result["samePosition"]) == (
        2,
        0,
        0,
    )


@pytest.mark.parametrize(
    "bad",
    [
        b"digests\t1\t{}\ncheck_history\t2\t{}\n",
        b'check_history\t2\t{"run": 1}\n',
        b'check_history\t2\t{"run": 1}\ndigests\t1\t{}\ncheck_history\t1\t{}\n',
        b'digests\t2\t{}\ncheck_history\t2\t{"run": 1}\n',
    ],
)
def test_reject_journal_drop_edit_or_reordering(bad):
    with pytest.raises(ValueError):
        audit.compare(batch(news(1)), batch(news(1), bad))


@pytest.mark.parametrize(
    "data",
    [
        news(1) + news(1),
        b"2\t{}\n",
        b'12\t{"url":"x\\n"}\n',
        b"2\t{not json}\n",
        b"2\t{bad}",
        b'\t{"url":"x"}\n',
        b"3\t{}\t{}\n",
        news(0),
        b"",
    ],
)
def test_invalid_records_rejected_without_values(data):
    with pytest.raises(ValueError) as err:
        audit.rows(data, "radar_news", False)
    assert "example.invalid" not in str(err.value)


def test_copy_must_contain_exactly_one_section(monkeypatch):
    sample = archive("radar_news", news(4))
    for data in (sample + sample, sample.replace(b"\\.\n", b""), news(4)):
        with pytest.raises(ValueError):
            audit.rows(data, "radar_news", True)
    monkeypatch.setattr(audit, "MAX", 8)
    with pytest.raises(ValueError):
        audit.rows(sample, "radar_news", True)


def test_profile_only_streams_selected_fields_and_never_accesses_db(
    tmp_path, monkeypatch
):
    class Stream(io.BytesIO):
        def readline(self, size=-1):
            assert 0 < size <= 65536
            return super().readline(size)

    header = b"COPY public.radar (collection, payload) FROM stdin;\n"
    data = header + b'docs\t"' + b"a" * 400000 + b'"\nprivate\t[]\nunknown\t{}\n\\.\n'
    result = audit.profile_rows(Stream(data))
    assert result == {
        "docs": {"largest": 400002, "total": 400002, "rows": 1},
        "other": {"largest": 2, "total": 4, "rows": 2},
    }
    for raw in (
        data[:-3],
        data + data,
        data.replace(b"docs", b"mismatch"),
        header + b"\t\n",
    ):
        with pytest.raises(ValueError):
            audit.profile_rows(Stream(raw))
    monkeypatch.setattr(audit, "checked_dump", lambda *args: tmp_path)
    monkeypatch.setattr(audit, "profile", lambda p: result if p == tmp_path else None)
    monkeypatch.setattr(audit, "identity", lambda: pytest.fail("database accessed"))
    assert audit.verify("x", 1, archive_sizes=True) == result


@pytest.fixture
def backup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    name = "stage-recovery-20261001T080000Z"
    base = tmp_path / "backups" / name
    base.mkdir(parents=True)
    (base / "test.dump").write_bytes(b"example")
    (base / "files.tar").write_bytes(b"files")
    (base / "SHA256SUMS").write_text(
        hashlib.sha256(b"example").hexdigest() + "  test.dump\n"
    )
    return base, sum(x.stat().st_size for x in base.iterdir())


def test_invalid_backup_or_remote_daemon_stops_before_docker(backup, monkeypatch):
    base, n = backup
    assert audit.checked_dump(base.name, n) == base / "test.dump"
    for wrong, size in (("../" + base.name, n), (base.name, n - 1), (base.name, n + 1)):
        with pytest.raises(ValueError):
            audit.checked_dump(wrong, size)
    monkeypatch.setenv("DOCKER_HOST", "remote")
    with pytest.raises(ValueError):
        audit.checked_dump(base.name, n)
    monkeypatch.delenv("DOCKER_HOST")
    (base / "test.dump").write_bytes(b"changed")
    with pytest.raises(ValueError):
        audit.checked_dump(base.name, n)


def test_reader_guard(backup, monkeypatch):
    base, n = backup
    monkeypatch.setattr(audit, "identity", lambda: ["test-identifier"])
    monkeypatch.setattr(audit, "archived", lambda _, t: archive(t, b"digests\t1\t{}\n"))

    def unsafe(_, sql):
        assert sql.startswith("SELECT current_database()")
        return b"radar_test|radar_reader|off|f\n"

    monkeypatch.setattr(audit, "current", unsafe)
    with pytest.raises(ValueError):
        audit.verify(base.name, n)


def test_dump_process_has_no_network_and_fails_closed(backup, monkeypatch):
    base, _ = backup
    args = audit.restore_args("radar_news")
    assert {
        "--read-only",
        "--network=none",
        "--table=radar_news",
        "--data-only",
        "--file=-",
        "--pull=never",
        "--log-driver=none",
    }.issubset(args)
    assert not any(v.startswith("--volume") for v in args)
    with pytest.raises(ValueError):
        audit.restore_args("not_selected")

    class Child:
        stdout = io.BytesIO(
            b"COPY public.radar (collection, payload) FROM stdin;\ndocs\t[]\n\\.\n"
        )

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def wait(self, timeout):
            return 1

        def kill(self):
            pass

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Child())
    with pytest.raises(ValueError):
        audit.profile(base / "test.dump")
