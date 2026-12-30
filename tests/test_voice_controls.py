import pytest

from qa import voice_controls as v


@pytest.mark.parametrize(
    "key,text",
    [
        ("0 5", "Ноль целых 0,5 %"),
        ("15 5", "15.5 процентов"),
        ("8", "8%"),
        ("150", "150 000 рублей"),
        ("150", "150 тысяч рублей"),
        ("150", "150 тыс. ₽"),
        ("150", "150000 ₽"),
        ("12", "12 млн"),
        ("12", "12 миллионов"),
        ("12", "12 000 000"),
        ("13", "13 дней."),
        ("500 700", "С пятисот, с 500 ₽ до 700 рублей."),
        ("19", "Стоимость равна 19 рублям"),
    ],
)
def test_synthetic_units(key, text):
    assert not any(v.compare(text, key, ()).values())


@pytest.mark.parametrize(
    "key,text",
    [
        ("0 5", "0 5%"),
        ("0 5", "0,5 рублей"),
        ("0 5", "50%"),
        ("0 5", "минус 0.5 процента"),
        ("8", "-8%"),
        ("8", "8 рублей"),
        ("150", "150 рублей"),
        ("150", "150 миллионов рублей"),
        ("12", "12 дней"),
        ("12", "120 000"),
        ("13", "13 месяцев"),
        ("45", "45"),
        ("500 700", "500 евро до 700 рублей"),
        ("500 700", "700 рублей до 500 рублей"),
        ("90", "90 дней 2"),
    ],
)
def test_wrong_values_must_not_pass_when_digit_sequences_are_similar(key, text):
    assert any(v.compare(text, key, ()).values())


def test_entire_control_has_explicit_checks():
    assert set(v.UNITS) == {d for _, d, _ in v.CONTROL if d}
    assert all(name in v.TERMS for _, _, terms in v.CONTROL for name in terms)


def test_changed_missing_name_is_regression_even_when_miss_count_did_not_change():
    first = v.compare("Точка 0,5%", "0 5", ("Сбер", "Точка"))
    other = v.compare("Сбер 0 5%", "0 5", ("Сбер", "Точка"))
    assert v.regressed({"k": first}, {"k": other}) == dict(
        digitMismatch=[], unitMismatch=["k"], added=[], missed=["k"]
    )
    with pytest.raises(ValueError):
        v.regressed({}, {})
    with pytest.raises(ValueError):
        v.regressed({"k": first}, {"a": other})
