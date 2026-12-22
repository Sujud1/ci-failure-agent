from inventory.report import invoice_lines, invoice_summary
from inventory.stock import Item


def test_invoice_lines():
    assert invoice_lines([Item("ab 1", 1.5, 2)]) == ["AB-1 x2 @ 1.50"]


def test_invoice_summary():
    assert invoice_summary([Item("a", 10.0, 3)]) == {"subtotal": 30.0, "total": 35.1}
