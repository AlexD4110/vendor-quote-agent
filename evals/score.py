"""Scoring rules, kept apart from the model call so they can be tested offline."""
import re
from itertools import permutations

from quote_agent.checks import FIELDS, Quote, normalise


def _plain(text: str) -> str:
    return re.sub(r"[^\w%$€£/.]+", " ", normalise(text)).strip(" .")


def _text_ok(expected: str, actual: str) -> bool:
    """Extra words are fine ("by March 5, 2027"). Missing words or extra numbers are not."""
    e, a = _plain(expected), _plain(actual)
    return bool(e) and f" {e} " in f" {a} " and re.findall(r"\d+", e) == re.findall(r"\d+", a)


def outcome(name: str, expected, q: Quote) -> str:
    """correct | missed (left blank) | wrong | invented (email does not say, model did)"""
    actual = getattr(q, name)
    if not expected:
        return "invented" if actual else "correct"
    if not actual:
        return "missed"
    if name == "price":
        ok = q.price_amount == expected["amount"] and q.currency == expected["currency"]
    elif name == "terms":
        ok = _plain(" ".join(sorted(expected))) == _plain(" ".join(sorted(actual.split("; ")))) or (
            all(_text_part(t, actual) for t in expected)
            and re.findall(r"\d+", " ".join(expected)) == re.findall(r"\d+", actual))
    else:
        ok = _text_ok(expected, actual)
    return "correct" if ok else "wrong"


def _text_part(expected: str, actual: str) -> bool:
    return f" {_plain(expected)} " in f" {_plain(actual)} "


def score_email(expected: dict, is_quote: bool, quotes: list[Quote]) -> dict:
    """Pair rows in the best order, then score all six fields of every expected row."""
    want = expected["items"]
    blank = Quote()
    padded = quotes + [blank] * max(0, len(want) - len(quotes))
    best = []
    for order in permutations(range(len(padded)), len(want)):
        got = [{"row": r, "field": f, "outcome": outcome(f, {**want[r], "vendor": expected["vendor"]}[f], padded[i]),
                "expected": {**want[r], "vendor": expected["vendor"]}[f], "actual": getattr(padded[i], f)}
               for r, i in enumerate(order) for f in FIELDS]
        if not best or sum(g["outcome"] == "correct" for g in got) > sum(b["outcome"] == "correct" for b in best):
            best = got
    return {"type_correct": is_quote == expected["is_quote"], "fields": best,
            "extra_rows": max(0, len(quotes) - len(want))}
