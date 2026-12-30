"""AgentMail access. The only file that can send email."""
import hashlib
import re
from dataclasses import dataclass, field
from email.utils import getaddresses
from html.parser import HTMLParser

from agentmail import AgentMail
from agentmail.core.api_error import ApiError

from . import config


@dataclass
class Email:
    message_id: str
    sender: str
    subject: str
    body: str
    received_at: str
    attachments: list[str] = field(default_factory=list)


@dataclass
class Draft:
    draft_id: str
    recipients: str
    subject: str
    body: str


def key_for(kind: str, ref: str) -> str:
    """Stable key, so a retry can never create or send a second copy."""
    return f"{kind}-{hashlib.sha256(ref.encode()).hexdigest()[:40]}"


def address(text: str) -> str:
    pairs = getaddresses([text or ""])
    return pairs[0][1].lower() if pairs else ""


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style", "head")
        if tag in ("br", "p", "div", "tr", "li", "table"):
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" ")

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style", "head") and self.skip > 0
        if tag in ("p", "div", "tr", "li", "table"):
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def missing_permission(error: ApiError) -> str | None:
    """The permission AgentMail says the key lacks, if that is the problem."""
    body = error.body
    get = body.get if isinstance(body, dict) else lambda name: getattr(body, name, None)
    if error.status_code != 403 or get("code") != "missing_permission":
        return None
    found = re.search(r"'([a-z_]+)' permission", get("fix") or "")
    return found[1] if found else "needed"


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html or "")
    return re.sub(r"\n\s*\n+", "\n\n", "".join(parser.out)).strip()


def pick_body(msg) -> str:
    """New text only, except for forwards: AgentMail can drop the forwarded part."""
    full = msg.text or html_to_text(msg.html or "")
    forwarded = re.match(r"\s*(fwd?|fw)\s*:", msg.subject or "", re.I) or re.search(
        r"forwarded message|begin forwarded", full, re.I)
    if forwarded:
        return full
    return msg.extracted_text or full


def _everyone(draft) -> str:
    return ", ".join([*(draft.to or []), *(draft.cc or []), *(draft.bcc or [])])


class Mailbox:
    def __init__(self):
        self.inbox = config.need("AGENTMAIL_INBOX")
        self.client = AgentMail(api_key=config.need("AGENTMAIL_API_KEY"), timeout=30)

    def unread_ids(self) -> list[str]:
        ids, token = [], None
        while True:
            page = self.client.inboxes.messages.list(
                self.inbox, labels=["unread"], ascending=True, limit=50, page_token=token)
            ids += [m.message_id for m in page.messages if address(m.from_) != self.inbox.lower()]
            token = page.next_page_token
            if not token:
                return ids

    def get(self, message_id: str) -> Email:
        m = self.client.inboxes.messages.get(self.inbox, message_id)
        names = [a.filename or "unnamed file" for a in m.attachments or [] if a.content_disposition != "inline"]
        return Email(m.message_id, m.from_, m.subject or "", pick_body(m), m.timestamp.isoformat(), names)

    def mark_read(self, message_id: str) -> None:
        self.client.inboxes.messages.update(
            self.inbox, message_id, add_labels=["read"], remove_labels=["unread"])

    def create_reply_draft(self, email: Email, body: str) -> Draft:
        d = self.client.inboxes.drafts.create(
            self.inbox, in_reply_to=email.message_id, text=body, client_id=key_for("draft", email.message_id))
        return Draft(d.draft_id, _everyone(d), d.subject or "", d.text or body)

    def get_draft(self, draft_id: str) -> Draft | None:
        try:
            d = self.client.inboxes.drafts.get(self.inbox, draft_id)
        except ApiError as e:
            if e.status_code == 404:
                return None
            raise
        return Draft(d.draft_id, _everyone(d), d.subject or "", d.text or "")

    def send_draft(self, draft_id: str) -> None:
        self.client.inboxes.drafts.send(self.inbox, draft_id, idempotency_key=key_for("send", draft_id))

    def delete_draft(self, draft_id: str) -> None:
        self.client.inboxes.drafts.delete(self.inbox, draft_id)

    def send_summary(self, day: str, subject: str, body: str) -> None:
        """Goes only to SUMMARY_TO from .env. No caller can choose another address."""
        self.client.inboxes.messages.send(
            self.inbox, to=config.need("SUMMARY_TO"), subject=subject, text=body,
            idempotency_key=key_for("summary", day))
