"""Checks that run after the model. The model proposes; this code decides.

Every value must be copied from the email. Anything that is not found there is
blanked and flagged, so an invented value never reaches the database.
"""
import re
import unicodedata
from dataclasses import dataclass, field

FIELDS = ("vendor", "item", "price", "quantity", "delivery_date", "terms")
LABELS = {
    "vendor": "vendor", "item": "item", "price": "price", "quantity": "quantity",
    "delivery_date": "delivery date", "terms": "terms",
}

_PLACEHOLDER = re.compile(
    r"^\W*(tb[acd]|to be (advised|agreed|confirmed|determined)|n/?a|none|unknown|pending"
    r"|(please )?see (the )?attach\w*|(as )?attached)\W*$", re.I)
_HEDGE = re.compile(r"\b(about|around|approx\w*|roughly|circa|estimated?|est|maybe|probably|ish)\b|~", re.I)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_SPECIFIC_DATE = re.compile(
    rf"\b{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b"
    r"|\b\d{1,2}\.?\s+[^\W\d]+\.?,?\s+\d{4}\b"  # any language, if day and year are given
    r"|\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b", re.I)
_NUMERIC_DATE = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}\b")
_LOOSE_DATE = re.compile(r"\b(week|month|end|beginning|early|mid|late)\b", re.I)

_CURRENCY = (r"US\$|C\$|CA\$|A\$|AU\$|\$|€|£|¥|\b(?:USD|CAD|AUD|EUR|GBP|JPY|CNY|INR|MXN|CHF)"
             r"|\beuros?\b|\bdollars?\b")
_CODES = {"US$": "USD", "C$": "CAD", "CA$": "CAD", "A$": "AUD", "AU$": "AUD", "€": "EUR", "£": "GBP",
          "EURO": "EUR", "EUROS": "EUR", "DOLLAR": "$", "DOLLARS": "$", "¥": "¥"}
_NUMBER = r"\d+(?:[.,]\d+)*"
_AMOUNT = re.compile(rf"(?:{_CURRENCY})\s*({_NUMBER})|({_NUMBER})\s*(?:{_CURRENCY})", re.I)


def normalise(text: str) -> str:
    """Make copies comparable: quote marks, dashes, wrapping and case."""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-"}))
    text = re.sub(r"(?m)^[ \t]*(?:>[ \t]*)+", "", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def appears_in(value: str, source: str) -> bool:
    """True if value is copied from source as whole words and whole numbers."""
    wanted = normalise(value)
    if not wanted:
        return False
    start = r"(?<!\w)(?<!\d[.,])" if wanted[0].isalnum() else ""
    end = r"(?!\w)(?![.,]\d)" if wanted[-1].isalnum() else ""
    return re.search(start + re.escape(wanted) + end, normalise(source)) is not None


def to_number(raw: str) -> float | None:
    if re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+|\d+,\d{1,2}", raw):  # 1.250,00 or 4,20
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_price(price: str, currency: str = "") -> tuple[float | None, str, int]:
    """Return (amount, currency, how many amounts were in the text)."""
    amounts = [a or b for a, b in _AMOUNT.findall(price)]
    if not amounts:
        amounts = re.findall(_NUMBER, price)[:1]
    found = re.findall(_CURRENCY, price, re.I) + re.findall(_CURRENCY, currency, re.I)
    codes = [_CODES.get(c.upper(), c.upper()) for c in found]
    # "$" alone does not say which dollar, so a named currency wins over it.
    code = next((c for c in codes if c != "$"), codes[0] if codes else "")
    return (to_number(amounts[0]) if amounts else None), code, len(amounts)


@dataclass
class Quote:
    vendor: str = ""
    item: str = ""
    price: str = ""
    quantity: str = ""
    delivery_date: str = ""
    terms: str = ""
    price_amount: float | None = None
    currency: str = ""
    flags: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)      # the email does not say
    unverified: list[str] = field(default_factory=list)   # the model's text was not in the email
    unclear: list[str] = field(default_factory=list)      # present, but vague


def _hedged(value: str, source: str) -> bool:
    if _HEDGE.search(value):
        return True
    src, val = normalise(source), normalise(value)
    at = src.find(val)
    return at > 0 and re.search(r"(\b(about|around|approx\w*|roughly|circa)|~)\s*$", src[max(0, at - 20):at]) is not None


def check_quote(raw: dict, vendor: str, source: str) -> Quote:
    """Turn one raw model row into a checked Quote."""
    quote = Quote()
    values = {**raw, "vendor": vendor}
    for name in FIELDS:
        given = values.get(name) or ""
        parts = [p.strip() for p in (given if isinstance(given, list) else [given]) if p and p.strip()]
        parts = [p for p in parts if not _PLACEHOLDER.match(p)]
        good = [p for p in parts if appears_in(p, source)]
        setattr(quote, name, "; ".join(good))
        if len(good) < len(parts):
            quote.unverified.append(name)
            quote.flags.append(f"{LABELS[name]}: model text not found in email, removed")
        elif not good:
            quote.missing.append(name)
            quote.flags.append(f"missing {LABELS[name]}")

    if quote.price:
        stated = raw.get("currency") or ""
        stated = stated if normalise(stated) in normalise(source) else ""
        quote.price_amount, quote.currency, count = parse_price(quote.price, stated)
        if quote.price_amount is None:
            quote.unclear.append("price")
            quote.flags.append("price has no number")
        elif _hedged(quote.price, source):
            quote.unclear.append("price")
            quote.flags.append("price is approximate")
        if count > 1:
            quote.unclear.append("price")
            quote.flags.append("price has more than one amount")
        if not quote.currency:
            quote.unclear.append("price")
            quote.flags.append("no currency given")
    if quote.quantity and (not re.search(r"\d", quote.quantity) or _hedged(quote.quantity, source)):
        quote.unclear.append("quantity")
        quote.flags.append("quantity is not exact")
    if quote.delivery_date:
        text = quote.delivery_date
        numeric = _NUMERIC_DATE.search(text)
        if not _SPECIFIC_DATE.search(text) or _LOOSE_DATE.search(text) or _hedged(text, source):
            quote.unclear.append("delivery_date")
            quote.flags.append("delivery is not a specific date")
        elif numeric and int(numeric[1]) <= 12 and int(numeric[2]) <= 12 and numeric[1] != numeric[2]:
            quote.unclear.append("delivery_date")
            quote.flags.append("day and month could be swapped")
        elif not re.search(r"\d{4}|[/.\-]\d{2}\b", text):
            quote.flags.append("delivery date has no year")
    return quote
