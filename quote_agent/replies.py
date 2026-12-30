"""Reply text comes from fixed templates, never from the model."""
import re

from .checks import LABELS, Quote

ASKS = {
    "vendor": "your company name", "item": "the item name or part number",
    "price": "the unit price and currency", "quantity": "the quantity the price applies to",
    "delivery_date": "a specific delivery date", "terms": "payment and shipping terms",
}


def _name(quote: Quote, number: int) -> str:
    text = re.sub(r"\s+", " ", quote.item).strip()
    return text[:80] if text else f"Item {number}"


def reply_body(quotes: list[Quote], signature: str) -> str:
    lines = []
    for number, q in enumerate(quotes, 1):
        # Do not ask for a value the model misread: the vendor may well have given it.
        needed = [f for f in LABELS if f in q.missing or f in q.unclear]
        if needed:
            lines.append(f"- {_name(q, number)}: " + ", ".join(ASKS[f] for f in needed))
    if lines:
        middle = "Before we can review it, please confirm:\n\n" + "\n".join(lines)
    else:
        middle = "We have what we need for now and will review it."
    return (f"Hello,\n\nThank you for your quote. {middle}\n\n"
            f"This message is not an order or an acceptance.\n\nRegards,\n{signature}\n")
