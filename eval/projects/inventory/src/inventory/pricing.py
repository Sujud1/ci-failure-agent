from .stock import Item

TAX_RATE = 0.17


def subtotal(items: list[Item]) -> float:
    return round(sum(i.price * i.qty for i in items), 2)


def total_with_tax(items: list[Item], rate: float = TAX_RATE) -> float:
    return round(subtotal(items) * (1 + rate), 2)


def bulk_discount(total: float, units: int) -> float:
    """10% off orders of 100 units or more."""
    return round(total * 0.9, 2) if units >= 100 else total
