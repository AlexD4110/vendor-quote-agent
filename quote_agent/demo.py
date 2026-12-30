"""Offline demo: sample emails, a fake mailbox, nothing sent.

Quote values come from the answer key, not from the model, so this shows the
page and the checks. It says nothing about extraction accuracy.
"""
import json

from . import config, db
from .checks import check_quote
from .extract import source_text
from .mail import Draft, Email
from .replies import reply_body


class FakeMailbox:
    def __init__(self, conn):
        self.conn = conn

    def get_draft(self, draft_id):
        d = self.conn.execute("SELECT * FROM drafts WHERE draft_id = ?", (draft_id,)).fetchone()
        return Draft(draft_id, d["recipients"], d["subject"], d["body"])

    def send_draft(self, draft_id):
        pass

    def delete_draft(self, draft_id):
        pass


def load(path=None):
    path = path or config.DEMO_DB_PATH
    path.unlink(missing_ok=True)
    conn = db.connect(path)
    for s in json.loads(config.SAMPLES_PATH.read_text()):
        email = Email(s["id"], s["from"], s["subject"], s["body"], s["received_at"])
        quotes, draft = [], None
        for row in s["expected"]["items"]:
            raw = {**row, "price": row["price"]["text"] if row["price"] else "",
                   "currency": (row["price"] or {}).get("currency_text", ""), "terms": row["terms"]}
            quotes.append(check_quote(raw, s["expected"]["vendor"] or "", source_text(email.sender, email.subject, email.body)))
        if s["expected"]["is_quote"]:
            draft = Draft(f"demo-{s['id']}", email.sender, f"Re: {email.subject}", reply_body(quotes, config.signature()))
        db.save_email(conn, email, "quote" if draft else "not_quote", [], quotes, draft)
    return conn
