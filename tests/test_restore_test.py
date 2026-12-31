"""An operational rehearsal must be unable to restore over an existing database."""

import pytest

from qa import restore_test as restore


def test_restore_rejects_non_test_archives_and_host_paths(tmp_path, monkeypatch):
    root = tmp_path / "isolated"
    label = "stage-recovery-20261229T195900Z"
    sha = "a" * 12
    backup = root / "backups" / label
    backup.mkdir(parents=True)
    monkeypatch.setattr(restore, "ROOT", root)
    monkeypatch.chdir(root)
    for file in ("files.tar", "test.dump"):
        (backup / file).touch()
    checks = backup / "SHA256SUMS"
    checks.write_text("0" * 64 + "  test.dump\n" + "1" * 64 + "  files.tar\n")
    assert restore.directory(label, sha) == backup
    for wrong in (
        "production",
        label + "/tmp",
        "../" + label,
        "",
        "before-api-1-0-20261229T195900Z",
    ):
        with pytest.raises(ValueError):
            restore.directory(wrong, sha)
    with pytest.raises(ValueError):
        restore.directory(label, "latest")
    for invalid in (
        "0" * 64 + "  /etc/hosts\n",
        checks.read_text() + "1" * 64 + "  third\n",
        "",
    ):
        checks.write_text(invalid)
        with pytest.raises(ValueError):
            restore.directory(label, sha)
    checks.write_text("0" * 64 + "  test.dump\n" + "1" * 64 + "  files.tar\n")
    (backup / "test.dump").rename(root / "outside")
    (backup / "test.dump").symlink_to(root / "outside")
    with pytest.raises(ValueError):
        restore.directory(label, sha)
