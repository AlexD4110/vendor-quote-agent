"""One plain-text summary a day, to SUMMARY_TO only."""
import json
from datetime import datetime, timedelta, timezone

from . import config, db


def build(conn, now: datetime | None = None) -> tuple[str, str]:
    now = now or datetime.now().astimezone()
    last = conn.execute("SELECT MAX(sent_at) FROM summaries").fetchone()[0]
    since = last or (now - timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec="seconds")
    emails = conn.execute("SELECT * FROM emails WHERE processed_at > ? ORDER BY received_at", (since,)).fetchall()
    states = dict(conn.execute("SELECT status, COUNT(*) FROM drafts GROUP BY status").fetchall())
    count = lambda s: sum(e["status"] == s for e in emails)
    lines = [
        f"New since the last summary: {count('quote')} quote emails, "
        f"{count('needs_review')} needing manual review, {count('not_quote')} other.",
        f"Replies waiting for your approval: {states.get('pending', 0)}",
    ]
    stuck = states.get("failed", 0) + states.get("sending", 0)
    if stuck:
        lines.append(f"Replies that did not send cleanly: {stuck}")
    lines.append("")
    for e in emails:
        if e["status"] == "needs_review":
            lines += [f"MANUAL REVIEW: {e['subject'][:100]} ({', '.join(json.loads(e['notes']))})", ""]
        for q in conn.execute("SELECT * FROM quotes WHERE message_id = ?", (e["message_id"],)):
            show = lambda name: q[name] or "MISSING"
            lines += [f"{show('vendor')}: {show('item')}",
                      f"  Price: {show('price')} | Quantity: {show('quantity')}",
                      f"  Delivery: {show('delivery_date')} | Terms: {show('terms')}"]
            flags = json.loads(q["flags"])
            if flags:
                lines.append(f"  Check: {', '.join(flags)}")
            lines.append("")
    return f"Vendor quotes: daily summary for {now:%Y-%m-%d}", "\n".join(lines).strip() + "\n"


def send_if_due(conn, mailbox, now: datetime | None = None) -> str:
    now = now or datetime.now().astimezone()
    day = f"{now:%Y-%m-%d}"
    if now.hour < config.summary_hour():
        return "Summary not due yet."
    subject, body = build(conn, now)
    with conn:  # claim the day first, so two runs cannot both send
        claimed = conn.execute("INSERT OR IGNORE INTO summaries VALUES (?, ?)", (day, db.now())).rowcount
    if not claimed:
        return "Summary already sent today."
    try:
        mailbox.send_summary(day, subject, body)
    except Exception:
        with conn:
            conn.execute("DELETE FROM summaries WHERE day = ?", (day,))
        raise
    return "Summary sent."
