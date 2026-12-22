from dataclasses import dataclass


@dataclass
class Item:
    sku: str
    price: float
    qty: int


def format_sku(sku: str) -> str:
    """Canonical SKU form: upper-case, dashes instead of spaces."""
    return sku.strip().upper().replace(" ", "-")


def restock(stock: dict[str, int], sku: str, amount: int) -> dict[str, int]:
    if amount <= 0:
        raise ValueError("amount must be positive")
    key = format_sku(sku)
    stock[key] = stock.get(key, 0) + amount
    return stock


def low_stock(stock: dict[str, int], threshold: int = 5) -> list[str]:
    return sorted(k for k, v in stock.items() if v < threshold)
