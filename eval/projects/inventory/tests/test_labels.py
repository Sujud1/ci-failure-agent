from inventory.stock import format_sku


def test_format_sku_spaces():
    assert format_sku(" ab 12 ") == "AB-12"


def test_format_sku_idempotent():
    assert format_sku("AB-12") == "AB-12"
