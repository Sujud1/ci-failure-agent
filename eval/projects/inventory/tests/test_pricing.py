from inventory.pricing import bulk_discount, subtotal, total_with_tax
from inventory.stock import Item

CART = [Item("a", 10.0, 2), Item("b", 2.5, 4)]


def test_subtotal():
    assert subtotal(CART) == 30.0


def test_subtotal_single():
    assert subtotal([Item("z", 4.0, 3)]) == 12.0


def test_total_with_tax():
    assert total_with_tax(CART) == 35.1


def test_bulk_discount_applies():
    assert bulk_discount(200.0, 100) == 180.0


def test_bulk_discount_small_order():
    assert bulk_discount(200.0, 99) == 200.0
