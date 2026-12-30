"""Read, extract, save, draft. Then approve or reject."""
import groq
from agentmail.core.api_error import ApiError

from . import config, db, mail
from .extract import ExtractionError, extract
from .mail import address
from .replies import reply_body


def process(conn, mailbox, client, message_id: str) -> str:
    """Handle one email. Raises on API errors, leaving the email unread for next time."""
    if not db.seen(conn, message_id):
        email = mailbox.get(message_id)
        notes, quotes, draft = [], [], None
        if email.attachments:
            notes.append("attachment not read: " + ", ".join(email.attachments))
        try:
            is_quote, quotes = extract(client, email.sender, email.subject, email.body)
            status = "quote" if is_quote else "not_quote"
        except ExtractionError as e:
            status = "needs_review"
            notes.append(str(e))
        if status == "quote":
            draft = mailbox.create_reply_draft(email, reply_body(quotes, config.signature()))
            if address(draft.recipients) != address(email.sender) or "," in draft.recipients:
                notes.append("reply would not go only to the sender, check the recipient")
        db.save_email(conn, email, status, notes, quotes, draft)
    else:
        status = "already saved"
    mailbox.mark_read(message_id)
    return status


def poll(conn, mailbox, client, log=print) -> int:
    done = 0
    for message_id in mailbox.unread_ids():
        try:
            status = process(conn, mailbox, client, message_id)
        except groq.RateLimitError:
            log("Groq rate limit reached. The remaining emails stay unread for the next run.")
            break
        except groq.AuthenticationError:
            raise config.ConfigError("Groq rejected GROQ_API_KEY.") from None
        except ApiError as e:
            if missing := mail.missing_permission(e):
                raise config.ConfigError(f"The AgentMail key is missing the {missing} permission. "
                                         "The README lists the ones it needs. The email stays unread.") from None
            log(f"Could not process an email (AgentMail error {e.status_code}). It stays unread for the next run.")
            continue
        except Exception as e:  # one bad email must not block the rest; it stays unread
            log(f"Could not process an email ({type(e).__name__}). It stays unread for the next run.")
            continue
        done += 1
        log(f"Processed 1 email: {status}")
    return done


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()) == " ".join(b.split())


def approve(conn, mailbox, message_id: str) -> tuple[bool, str]:
    """Send one draft, once. Only the Approve button calls this."""
    if not db.move_draft(conn, message_id, ("pending", "failed"), "sending"):
        return False, "This reply was already handled."
    row = conn.execute("SELECT * FROM drafts WHERE message_id = ?", (message_id,)).fetchone()
    try:
        live = mailbox.get_draft(row["draft_id"])
        # None means it is gone, perhaps sent by an earlier try. The send key makes a retry safe.
        if live and not (_same(live.body, row["body"]) and _same(live.recipients, row["recipients"])):
            db.move_draft(conn, message_id, ("sending",), "failed", "draft was changed in AgentMail")
            return False, "Not sent: the draft in AgentMail no longer matches what is shown here."
        mailbox.send_draft(row["draft_id"])
    except Exception as e:
        db.move_draft(conn, message_id, ("sending",), "failed", type(e).__name__)
        return False, f"Sending failed ({type(e).__name__}). Check AgentMail before trying again."
    db.move_draft(conn, message_id, ("sending",), "sent")
    return True, "Reply sent."


def reject(conn, mailbox, message_id: str) -> tuple[bool, str]:
    if not db.move_draft(conn, message_id, ("pending",), "rejected"):
        return False, "This reply was already handled."
    row = conn.execute("SELECT draft_id FROM drafts WHERE message_id = ?", (message_id,)).fetchone()
    try:
        mailbox.delete_draft(row["draft_id"])
    except Exception as e:
        return True, f"Rejected, nothing sent. The draft is still in AgentMail ({type(e).__name__})."
    return True, "Rejected. Nothing was sent."
