import pytest

from inventory.stock import low_stock, restock


def test_restock_new_item():
    assert restock({}, "ab 1", 3) == {"AB-1": 3}


def test_restock_existing():
    assert restock({"AB-1": 2}, "ab-1", 5) == {"AB-1": 7}


def test_restock_rejects_zero():
    with pytest.raises(ValueError):
        restock({}, "x", 0)


def test_low_stock():
    assert low_stock({"A": 1, "B": 10, "C": 4}) == ["A", "C"]
