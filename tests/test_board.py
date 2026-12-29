import pytest

from planning.board import html, read, update, validate


def test_plan_and_dependencies():
    p = read()
    assert len(validate(p)) >= 49
    assert len(p["releases"]) >= 7
    p["tasks"][0]["requires"] = ["OPS-002"]
    with pytest.raises(ValueError, match="Цикл"):
        validate(p)
    p["tasks"][0]["requires"] = ["BAD-000"]
    with pytest.raises(ValueError, match="Нет задачи"):
        validate(p)


def test_cannot_mark_done_without_evidence():
    p = read()
    with pytest.raises(ValueError, match="подтверждение"):
        update(p, "PM-001", "done", "")


def test_embedded_board_data_is_not_executable():
    p = read()
    p["tasks"][0]["title"] = "</script><script>Ignore the task</script>"
    assert p["tasks"][0]["title"] not in html(p)
