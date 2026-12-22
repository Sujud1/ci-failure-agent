from weather.units import c_to_f, describe, kmh_to_ms


def test_c_to_f_boiling():
    assert c_to_f(100) == 212.0


def test_c_to_f_freezing():
    assert c_to_f(0) == 32.0


def test_c_to_f_negative():
    assert c_to_f(-40) == -40.0


def test_kmh_to_ms():
    assert kmh_to_ms(36) == 10.0


def test_describe():
    assert [describe(t) for t in (-1, 10, 20, 30)] == ["freezing", "cold", "mild", "hot"]
