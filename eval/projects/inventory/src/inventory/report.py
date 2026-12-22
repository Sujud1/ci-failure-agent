from .pricing import subtotal, total_with_tax
from .stock import Item, format_sku


def invoice_lines(items: list[Item]) -> list[str]:
    return [f"{format_sku(i.sku)} x{i.qty} @ {i.price:.2f}" for i in items]


def invoice_summary(items: list[Item]) -> dict[str, float]:
    return {"subtotal": subtotal(items), "total": total_with_tax(items)}
