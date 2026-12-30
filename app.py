"""Streamlit page: compare quotes, approve or reject replies.

Email content is shown only through plain-text widgets or through ui.py, which
escapes it, so a vendor email cannot add links, images or scripts to this page.
"""
import json
import sys

import pandas as pd
import streamlit as st

from quote_agent import config, db, ui
from quote_agent.pipeline import approve, reject

DEMO = "--demo" in sys.argv
FIELDS = {"vendor": "Vendor", "item": "Item", "flags": "Check", "price": "Price", "quantity": "Quantity",
          "delivery_date": "Delivery", "terms": "Terms"}

st.set_page_config(page_title="Vendor quotes", layout="wide")
if DEMO and not config.DEMO_DB_PATH.exists():
    from quote_agent.demo import load
    load().close()
DB_PATH = config.DEMO_DB_PATH if DEMO else config.DB_PATH
conn = db.connect(DB_PATH)


def mailbox(conn):
    if DEMO:
        from quote_agent.demo import FakeMailbox
        return FakeMailbox(conn)
    from quote_agent.mail import Mailbox
    return Mailbox()


def decide(action, message_id):
    # Streamlit runs clicks on another thread, and SQLite connections cannot cross threads.
    own = db.connect(DB_PATH)
    try:
        st.session_state["result"] = action(own, mailbox(own), message_id)
    except config.ConfigError as e:
        st.session_state["result"] = (False, str(e))
    finally:
        own.close()


for sheet in ("kairo-1.0.0.css", "dashboard.css"):
    st.html(config.ROOT / "assets" / sheet)
st.html(ui.header())
if DEMO:
    st.warning("Sample data. All vendors are made up, values come from the answer key, and nothing is sent.")
if "result" in st.session_state:
    ok, message = st.session_state.pop("result")
    (st.success if ok else st.error)(message)

rows = [dict(r) for r in conn.execute(
    "SELECT q.*, e.sender, e.received_at FROM quotes q JOIN emails e USING (message_id) ORDER BY q.item, q.price_amount")]
for r in rows:
    r["flags"] = json.loads(r["flags"])

drafts = conn.execute(
    "SELECT d.*, e.sender, e.subject AS email_subject, e.body AS email_body, e.notes FROM drafts d"
    " JOIN emails e USING (message_id) ORDER BY e.received_at").fetchall()
waiting = [d for d in drafts if d["status"] in ("pending", "failed", "sending")]
others = conn.execute("SELECT * FROM emails WHERE status != 'quote' ORDER BY received_at DESC").fetchall()

st.html(ui.figures([
    (len(waiting), "replies waiting for you"),
    (len(rows), "quotes saved"),
    (sum(bool(r["flags"]) for r in rows), "quotes with something to check"),
    (sum(e["status"] == "needs_review" for e in others), "emails needing manual review"),
]))

st.html(ui.section("Compare", "Quotes side by side"))
if not rows:
    st.info("No quotes yet. Run: python -m quote_agent run")
else:
    search = st.text_input("Find an item or vendor", placeholder="for example: hex bolts")
    shown = [r for r in rows if search.lower() in f"{r['item']} {r['vendor']}".lower()]
    by_id = {r["id"]: r for r in shown}
    picked = st.multiselect(
        "Pick up to 4 quotes", list(by_id), default=list(by_id)[:3], max_selections=4,
        format_func=lambda i: f"{by_id[i]['vendor'] or 'Unknown vendor'}: {by_id[i]['item'] or 'unknown item'}"
                              f" ({by_id[i]['quantity'] or 'no quantity'})")
    if picked:
        st.html(ui.quote_cards([by_id[i] for i in picked]))
    st.caption("Prices are shown as the vendor wrote them. Currencies and units are not converted.")
    st.html(ui.section("All quotes", f"{len(shown)} in the list"))
    cells = [{label: ", ".join(r["flags"]) if name == "flags" else r[name] or "MISSING"
              for name, label in FIELDS.items()} for r in shown]
    st.dataframe(pd.DataFrame(cells, columns=list(FIELDS.values())), hide_index=True, width="stretch",
                 column_config={FIELDS["flags"]: st.column_config.TextColumn(width=230)})

st.html(ui.section("Replies", f"{len(waiting)} waiting for you" if waiting else "Nothing waiting"))
for n, d in enumerate(waiting):
    with st.container(key=f"reply-{n}"):
        st.text(f"To: {d['recipients']}\nSubject: {d['subject']}")
        for note in json.loads(d["notes"]):
            st.text(f"Note: {note}")
        left, right = st.columns(2)
        left.caption("Vendor email")
        left.code(d["email_body"], language=None, wrap_lines=True, height=260)
        right.caption("Your reply")
        right.code(d["body"], language=None, wrap_lines=True, height=260)
        if d["status"] == "sending":
            st.warning("This reply was being sent when the app stopped. Check AgentMail to see if it went out.")
            continue
        if d["status"] == "failed":
            st.error("The last try to send this failed. Check AgentMail before trying again.")
        yes, no, _ = st.columns([1, 1, 4])
        yes.button("Try again" if d["status"] == "failed" else "Approve and send", key=f"yes-{d['message_id']}",
                   type="primary", on_click=decide, args=(approve, d["message_id"]))
        if d["status"] == "pending":
            no.button("Reject", key=f"no-{d['message_id']}", on_click=decide, args=(reject, d["message_id"]))

done = [d for d in drafts if d["status"] in ("sent", "rejected")]
if done:
    st.html(ui.section("Decided", "Sent and rejected"))
    st.dataframe(pd.DataFrame([{"To": d["recipients"], "Subject": d["subject"], "Result": d["status"],
                                "When": d["decided_at"]} for d in done]), hide_index=True, width="stretch")

if others:
    st.html(ui.section("Other mail", "Not saved as quotes"))
    st.dataframe(pd.DataFrame([{
        "From": e["sender"], "Subject": e["subject"],
        "Status": "Needs manual review" if e["status"] == "needs_review" else "Not a quote",
        "Notes": ", ".join(json.loads(e["notes"]))} for e in others]), hide_index=True, width="stretch")
