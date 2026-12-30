"""SQLite storage."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .checks import Quote

SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
  message_id TEXT PRIMARY KEY, sender TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
  received_at TEXT NOT NULL, processed_at TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('quote', 'not_quote', 'needs_review')),
  notes TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS quotes (
  id INTEGER PRIMARY KEY, message_id TEXT NOT NULL REFERENCES emails(message_id),
  vendor TEXT, item TEXT, price TEXT, price_amount REAL, currency TEXT,
  quantity TEXT, delivery_date TEXT, terms TEXT, flags TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS drafts (
  message_id TEXT PRIMARY KEY REFERENCES emails(message_id), draft_id TEXT NOT NULL,
  recipients TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'sending', 'sent', 'failed', 'rejected')),
  error TEXT NOT NULL DEFAULT '', decided_at TEXT);
CREATE TABLE IF NOT EXISTS summaries (day TEXT PRIMARY KEY, sent_at TEXT NOT NULL);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def seen(conn, message_id: str) -> bool:
    return conn.execute("SELECT 1 FROM emails WHERE message_id = ?", (message_id,)).fetchone() is not None


def save_email(conn, email, status: str, notes: list[str], quotes: list[Quote], draft=None) -> bool:
    """Save the email, its quotes and its draft together. False if it was already saved."""
    with conn:
        added = conn.execute(
            "INSERT OR IGNORE INTO emails VALUES (?,?,?,?,?,?,?,?)",
            (email.message_id, email.sender, email.subject, email.body, email.received_at, now(),
             status, json.dumps(notes))).rowcount
        if not added:
            return False
        for q in quotes:
            conn.execute(
                "INSERT INTO quotes (message_id, vendor, item, price, price_amount, currency, quantity,"
                " delivery_date, terms, flags) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (email.message_id, q.vendor or None, q.item or None, q.price or None, q.price_amount,
                 q.currency or None, q.quantity or None, q.delivery_date or None, q.terms or None,
                 json.dumps(q.flags)))
        if draft:
            conn.execute(
                "INSERT INTO drafts (message_id, draft_id, recipients, subject, body) VALUES (?,?,?,?,?)",
                (email.message_id, draft.draft_id, draft.recipients, draft.subject, draft.body))
    return True


def move_draft(conn, message_id: str, from_states: tuple[str, ...], to: str, error: str = "") -> bool:
    """Change a draft's state only if it is still in an expected one. Stops double sends."""
    marks = ",".join("?" * len(from_states))
    with conn:
        return conn.execute(
            f"UPDATE drafts SET status = ?, error = ?, decided_at = ? WHERE message_id = ? AND status IN ({marks})",
            (to, error, now(), message_id, *from_states)).rowcount == 1
