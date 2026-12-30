import json
from datetime import datetime, timedelta
from types import SimpleNamespace as NS

import groq
import httpx
import pytest

from quote_agent import db, pipeline, summary
from quote_agent.extract import ExtractionError, call_model
from quote_agent.mail import Draft, Email, Mailbox, html_to_text, pick_body

GOOD = {"is_quote": True, "vendor": "Bramblefork", "items": [{
    "item": "bolts", "price": "$2 each", "currency": "$", "quantity": "10", "delivery_date": "", "terms": ["Net 30"]}]}
BODY = "Bramblefork: bolts, $2 each, 10, Net 30"


class Model:
    """Stands in for the Groq client."""
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []
        self.chat = NS(completions=NS(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        text, finish = r if isinstance(r, tuple) else (json.dumps(r), "stop")
        return NS(choices=[NS(finish_reason=finish, message=NS(content=text))])


class Box:
    def __init__(self, *emails, reply_to=None):
        self.emails = {e.message_id: e for e in emails}
        self.unread, self.reply_to = list(self.emails), reply_to
        self.drafts, self.sent, self.deleted, self.summaries, self.fail = {}, [], [], [], None

    def unread_ids(self): return list(self.unread)
    def get(self, i): return self.emails[i]
    def mark_read(self, i): self.unread.remove(i)
    def create_reply_draft(self, e, body):
        d = Draft("d-" + e.message_id, self.reply_to or e.sender, "Re: " + e.subject, body)
        self.drafts[d.draft_id] = d
        return d
    def get_draft(self, i): return self.drafts.get(i)
    def send_draft(self, i):
        if self.fail: raise self.fail
        self.sent.append(i)
    def delete_draft(self, i): self.deleted.append(i)
    def send_summary(self, day, subject, body):
        if self.fail: raise self.fail
        self.summaries.append((day, body))


def mail(i="m1", body=BODY, **kw):
    return Email(i, "Dana <dana@bramblefork.example>", "Quote", body, "2027-01-05T09:00:00+00:00", **kw)


def api_error(kind, status):
    return kind("x", response=httpx.Response(status, request=httpx.Request("POST", "https://x")), body=None)


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def draft_status(conn, i="m1"):
    return conn.execute("SELECT status FROM drafts WHERE message_id = ?", (i,)).fetchone()[0]


def test_new_email_is_saved_and_drafted_but_never_sent(conn):
    box = Box(mail(attachments=["prices.pdf"]))
    assert pipeline.poll(conn, box, Model(GOOD), log=lambda *_: None) == 1
    row = conn.execute("SELECT * FROM quotes").fetchone()
    assert (row["vendor"], row["price_amount"], row["delivery_date"]) == ("Bramblefork", 2, None)
    assert "missing delivery date" in json.loads(row["flags"])
    assert "a specific delivery date" in box.drafts["d-m1"].body
    assert "attachment not read: prices.pdf" in conn.execute("SELECT notes FROM emails").fetchone()[0]
    assert box.sent == [] and box.unread == []


def test_model_gets_no_tools_and_email_stays_between_random_markers():
    a, b = Model(GOOD), Model(GOOD)
    call_model(a, "hello"); call_model(b, "hello")
    assert "tools" not in a.calls[0] and a.calls[0]["response_format"]["json_schema"]["strict"] is True
    assert "hello" not in a.calls[0]["messages"][0]["content"]
    assert a.calls[0]["messages"][1] != b.calls[0]["messages"][1]


def test_bad_output_is_retried_once_then_goes_to_review(conn):
    assert call_model(Model(("nope", "stop"), GOOD), "x").vendor == "Bramblefork"
    with pytest.raises(ExtractionError):
        call_model(Model(("{", "length"), ("{}", "stop")), "x")
    box = Box(mail())
    pipeline.poll(conn, box, Model(("", "stop"), ("", "stop")), log=lambda *_: None)
    assert conn.execute("SELECT status FROM emails").fetchone()[0] == "needs_review" and not box.drafts


def test_long_email_goes_to_review_without_calling_the_model(conn):
    model = Model()
    pipeline.poll(conn, Box(mail(body="x" * 30_000)), model, log=lambda *_: None)
    assert conn.execute("SELECT status FROM emails").fetchone()[0] == "needs_review" and not model.calls


def test_rate_limit_leaves_the_rest_unread(conn):
    box = Box(mail("m1"), mail("m2"), mail("m3"))
    model = Model(GOOD, api_error(groq.RateLimitError, 429))
    assert pipeline.poll(conn, box, model, log=lambda *_: None) == 1
    assert box.unread == ["m2", "m3"]


def test_one_failing_email_does_not_block_the_next(conn):
    box = Box(mail("m1"), mail("m2"))
    pipeline.poll(conn, box, Model(api_error(groq.InternalServerError, 500), GOOD), log=lambda *_: None)
    assert box.unread == ["m1"] and db.seen(conn, "m2") and not db.seen(conn, "m1")


def test_already_saved_email_is_not_processed_twice(conn):
    box = Box(mail())
    pipeline.poll(conn, box, Model(GOOD), log=lambda *_: None)
    box.unread = ["m1"]
    pipeline.poll(conn, box, Model(), log=lambda *_: None)
    assert conn.execute("SELECT COUNT(*) FROM quotes").fetchone()[0] == 1 and box.unread == []


def test_approve_sends_once(conn):
    box = Box(mail())
    pipeline.poll(conn, box, Model(GOOD), log=lambda *_: None)
    assert pipeline.approve(conn, box, "m1")[0] and not pipeline.approve(conn, box, "m1")[0]
    assert box.sent == ["d-m1"] and not pipeline.reject(conn, box, "m1")[0]


def test_reject_sends_nothing_and_cannot_be_approved_after(conn):
    box = Box(mail())
    pipeline.poll(conn, box, Model(GOOD), log=lambda *_: None)
    assert pipeline.reject(conn, box, "m1")[0] and not pipeline.approve(conn, box, "m1")[0]
    assert box.sent == [] and box.deleted == ["d-m1"]


@pytest.mark.parametrize("change", [{"body": "I accept your price"}, {"recipients": "other@evil.example"}])
def test_changed_draft_is_not_sent(conn, change):
    box = Box(mail())
    pipeline.poll(conn, box, Model(GOOD), log=lambda *_: None)
    vars(box.drafts["d-m1"]).update(change)
    assert not pipeline.approve(conn, box, "m1")[0]
    assert box.sent == [] and draft_status(conn) == "failed"


def test_failed_send_can_be_tried_again(conn):
    box = Box(mail())
    pipeline.poll(conn, box, Model(GOOD), log=lambda *_: None)
    box.fail = TimeoutError()
    assert not pipeline.approve(conn, box, "m1")[0] and draft_status(conn) == "failed"
    box.fail = None
    assert pipeline.approve(conn, box, "m1")[0] and draft_status(conn) == "sent"


def test_redirected_reply_is_noted(conn):
    pipeline.poll(conn, Box(mail(), reply_to="victim@else.example"), Model(GOOD), log=lambda *_: None)
    assert "check the recipient" in conn.execute("SELECT notes FROM emails").fetchone()[0]


def test_summary_once_a_day_after_the_hour(conn, monkeypatch):
    monkeypatch.setenv("SUMMARY_HOUR", "17")
    box = Box(mail())
    pipeline.poll(conn, box, Model(GOOD), log=lambda *_: None)
    today = datetime.now().astimezone().replace(hour=18)
    assert summary.send_if_due(conn, box, today.replace(hour=9)) == "Summary not due yet."
    box.fail = TimeoutError()
    with pytest.raises(TimeoutError):
        summary.send_if_due(conn, box, today)
    box.fail = None
    assert summary.send_if_due(conn, box, today) == "Summary sent."
    assert summary.send_if_due(conn, box, today) == "Summary already sent today."
    assert len(box.summaries) == 1
    assert "Delivery: MISSING" in box.summaries[0][1] and "approval: 1" in box.summaries[0][1]
    assert "0 quote emails" in summary.build(conn, today + timedelta(days=1))[1]


def msg(**kw):
    return NS(**{"text": None, "html": None, "extracted_text": None, "subject": "", **kw})


def test_body_choice():
    assert pick_body(msg(text="new\n> old", extracted_text="new")) == "new"
    assert "quote" in pick_body(msg(subject="Fwd: x", text="see below\nquote", extracted_text="see below"))
    assert html_to_text("<style>x{}</style><p>Price</p><script>bad()</script>$2") == "Price\n$2"


def test_agentmail_calls_match_the_installed_sdk(monkeypatch):
    """Run the real SDK against a fake server, so argument names are checked."""
    monkeypatch.setenv("AGENTMAIL_API_KEY", "test"); monkeypatch.setenv("AGENTMAIL_INBOX", "q@agentmail.to")
    monkeypatch.setenv("SUMMARY_TO", "me@example.com")
    seen = []
    t = "2027-01-05T09:00:00Z"
    item = {"inbox_id": "q@agentmail.to", "thread_id": "t", "message_id": "<a@b>", "labels": ["unread"], "timestamp": t,
            "from": "D <d@v.example>", "to": ["q@agentmail.to"], "size": 1, "updated_at": t, "created_at": t}
    draft = {"inbox_id": "q@agentmail.to", "draft_id": "d1", "labels": [], "updated_at": t, "created_at": t,
             "to": ["d@v.example"], "subject": "Re: x", "text": "hi"}

    def serve(req):
        seen.append((req.method, req.url.path, req.headers.get("idempotency-key"), req.content.decode()))
        path = req.url.path
        if path.endswith("/send"): return httpx.Response(200, json={"message_id": "m", "thread_id": "t"})
        if "/drafts" in path: return httpx.Response(200, json=draft)
        if req.method == "PATCH": return httpx.Response(200, json={"message_id": "m", "labels": []})
        if path.endswith("/messages"): return httpx.Response(200, json={"count": 1, "messages": [
            item, {**item, "message_id": "own", "from": "q@agentmail.to"}]})
        return httpx.Response(200, json={**item, "text": "hello", "subject": "x"})

    import agentmail
    real = agentmail.AgentMail
    monkeypatch.setattr("quote_agent.mail.AgentMail", lambda **kw: real(
        **kw, httpx_client=httpx.Client(transport=httpx.MockTransport(serve))))
    box = Mailbox()
    assert box.unread_ids() == ["<a@b>"]
    email = box.get("<a@b>")
    assert (email.sender, email.body) == ("D <d@v.example>", "hello")
    box.mark_read("<a@b>")
    assert box.create_reply_draft(email, "hi").recipients == "d@v.example"
    assert box.get_draft("d1").body == "hi"
    box.send_draft("d1"); box.send_summary("2027-01-05", "s", "b")
    sends = [s for s in seen if s[1].endswith("/send")]
    assert len(sends) == 2 and all(s[2] for s in sends)
    created = next(s for s in seen if s[0] == "POST" and s[1].endswith("/drafts"))
    assert json.loads(created[3])["in_reply_to"] == "<a@b>" and "@" not in json.loads(created[3])["client_id"]


@pytest.mark.parametrize("as_dict", [True, False])
def test_missing_agentmail_permission_is_named(conn, monkeypatch, as_dict):
    from agentmail.core.api_error import ApiError
    from quote_agent.config import ConfigError
    body = {"code": "missing_permission", "fix": "This API key does not have the 'draft_create' permission. Retry"}

    def denied(*args):
        raise ApiError(status_code=403, body=body if as_dict else NS(**body))
    monkeypatch.setattr(pipeline, "process", denied)
    with pytest.raises(ConfigError, match="draft_create"):
        pipeline.poll(conn, NS(unread_ids=lambda: ["m1"]), None)
