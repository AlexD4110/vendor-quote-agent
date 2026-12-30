"""Kairo-styled HTML for the page.

Vendor text comes from strangers. Every value goes through escape() here, so
it can only ever appear as text. The page runs no custom JavaScript.
"""
from html import escape


def _block(inner: str, extra: str = "") -> str:
    return f'<div class="kr vq {extra}">{inner}</div>'


def header() -> str:
    return _block('<div class="kr-brand"><span class="kr-mark" aria-hidden="true"><b>V</b><sup>✦</sup></span>'
                  'Quote desk</div><span class="kr-eyebrow"><i></i>Replies wait for your approval</span>'
                  '<h1>Vendor <span class="kr-grad">quotes</span></h1>')


def section(label: str, title: str) -> str:
    return _block(f'<span class="kr-eyebrow">{escape(label)}</span><h2>{escape(title)}</h2>', "vq-section")


def figures(items: list[tuple[int, str]]) -> str:
    return _block('<div class="vq-figures">' + "".join(
        f'<div class="vq-figure"><div class="kr-stat-num">{int(n)}</div><p>{escape(text)}</p></div>'
        for n, text in items) + "</div>")


def _value(text: str | None) -> str:
    return escape(text) if text else '<span class="vq-missing">Missing</span>'


def quote_cards(rows: list[dict]) -> str:
    cards = []
    for r in rows:
        details = "".join(f"<div><dt>{label}</dt><dd>{_value(r[name])}</dd></div>" for name, label in (
            ("quantity", "Quantity"), ("delivery_date", "Delivery"), ("terms", "Terms")))
        flags = "".join(f"<li>{escape(f)}</li>" for f in r["flags"]) or '<li class="vq-clear">Nothing flagged</li>'
        cards.append(f'<article class="kr-card"><span class="kr-tag">{_value(r["vendor"])}</span>'
                     f'<h3>{_value(r["item"])}</h3><div class="vq-price">{_value(r["price"])}</div>'
                     f'<dl>{details}</dl><ul class="vq-flags">{flags}</ul></article>')
    return _block(f'<div class="vq-cards">{"".join(cards)}</div>')
