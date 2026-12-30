import json

import pytest

from evals.score import score_email
from quote_agent import config
from quote_agent.checks import appears_in, check_quote, parse_price
from quote_agent.extract import source_text
from quote_agent.replies import reply_body

SAMPLES = json.loads(config.SAMPLES_PATH.read_text())
ROW = {"item": "", "price": "", "currency": "", "quantity": "", "delivery_date": "", "terms": []}


def key_quotes(s):
    """The answer key, in the shape the model returns."""
    src = source_text(s["from"], s["subject"], s["body"])
    return [check_quote({**i, "price": i["price"]["text"] if i["price"] else "",
                         "currency": (i["price"] or {}).get("currency_text", "")},
                        s["expected"]["vendor"], src) for i in s["expected"]["items"]]


def test_fifteen_labelled_samples():
    assert len(SAMPLES) == 15
    assert all(s["sample_data"] and ".example" in s["from"] for s in SAMPLES)


@pytest.mark.parametrize("s", SAMPLES, ids=lambda s: s["id"])
def test_answer_key_passes_the_checks_and_scores_full_marks(s):
    quotes = key_quotes(s)
    assert not any(q.unverified for q in quotes)
    result = score_email(s["expected"], s["expected"]["is_quote"], quotes)
    assert [f for f in result["fields"] if f["outcome"] != "correct"] == []


@pytest.mark.parametrize("value,text,found", [
    ("$4.20 each", "price is $4.20  each", True),
    ("Net 30", "terms:\n> net\n> 30", True),
    ("5", "500 units", False), ("50", "1,050 units", False), ("4.2", "$4.20", False),
    ("$4.2", "$4.20", False), ("$4", "$4.20", False), ("", "anything", False), ("Net 60", "Net 30", False),
])
def test_appears_in(value, text, found):
    assert appears_in(value, text) is found


@pytest.mark.parametrize("price,currency,result", [
    ("$0.42 USD each", "", (.42, "USD", 1)), ("1.250,00 EUR", "", (1250, "EUR", 1)), ("€4,20", "", (4.2, "EUR", 1)),
    ("$1,140.00", "CAD", (1140, "CAD", 1)), ("$42.00 per 100", "", (42, "$", 1)), ("$4 per pound", "", (4, "$", 1)),
    ("$4 to $5", "", (4, "$", 2)), ("12.50", "", (12.5, "", 1)), ("call us", "", (None, "", 0)),
])
def test_parse_price(price, currency, result):
    assert parse_price(price, currency) == result


def test_invented_value_is_removed_and_flagged():
    q = check_quote({**ROW, "item": "bolts", "price": "$9.99 each"}, "Acme", "Acme sells bolts")
    assert q.price == "" and q.price_amount is None and q.unverified == ["price"]
    assert "price: model text not found in email, removed" in q.flags
    assert "unit price" not in reply_body([q], "Me")  # do not ask the vendor about our own misread


def test_placeholder_counts_as_missing():
    q = check_quote({**ROW, "price": "see attached", "delivery_date": "TBD"}, "", "see attached TBD")
    assert {"price", "delivery_date"} <= set(q.missing)


@pytest.mark.parametrize("text,flag", [
    ("about two weeks", "delivery is not a specific date"), ("week of March 3", "delivery is not a specific date"),
    ("03/04/2027", "day and month could be swapped"), ("March 3", "delivery date has no year"),
])
def test_vague_dates_are_kept_and_flagged(text, flag):
    q = check_quote({**ROW, "delivery_date": text}, "", f"ships {text}")
    assert q.delivery_date == text and flag in q.flags


@pytest.mark.parametrize("text", ["March 5, 2027", "15. März 2027", "2027-02-03", "19 March 2027", "13/04/2027"])
def test_clear_dates_are_not_flagged(text):
    q = check_quote({**ROW, "delivery_date": text}, "", text)
    assert not [f for f in q.flags if "deliver" in f or "day" in f]


def test_hedge_word_outside_the_copied_text_is_seen():
    q = check_quote({**ROW, "price": "$11 per roll"}, "", "would be around $11 per roll")
    assert "price is approximate" in q.flags


def test_scorer_catches_errors():
    s = SAMPLES[2]  # price is missing in this email
    quotes = key_quotes(s)
    quotes[0].price, quotes[0].quantity, quotes[0].terms = "$5", "20 boxes", ""
    got = {f["field"]: f["outcome"] for f in score_email(s["expected"], True, quotes)["fields"]}
    assert (got["price"], got["quantity"], got["terms"]) == ("invented", "wrong", "missed")
    assert all(f["outcome"] != "correct" for f in score_email(SAMPLES[0]["expected"], True, [])["fields"])
