import sys

from streamlit.testing.v1 import AppTest

from quote_agent import config, demo


def test_page_approve_and_reject(tmp_path, monkeypatch):
    path = tmp_path / "demo.db"
    monkeypatch.setattr(config, "DEMO_DB_PATH", path)
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo"])
    conn = demo.load(path)
    page = AppTest.from_file(str(config.ROOT / "app.py"), default_timeout=30).run()
    assert not page.exception and "Sample data" in page.warning[0].value
    page.button(key="yes-sample-01").click().run()
    assert page.success[0].value == "Reply sent."
    page.button(key="no-sample-02").click().run()
    assert not page.exception
    states = dict(conn.execute("SELECT message_id, status FROM drafts WHERE message_id IN ('sample-01','sample-02')").fetchall())
    assert states == {"sample-01": "sent", "sample-02": "rejected"}
    page.text_input[0].input("pallet").run()
    assert not page.exception and len(page.dataframe[0].value) == 2


def test_a_click_works_on_a_different_thread(tmp_path, monkeypatch):
    """Streamlit runs a click on a new thread, where the page's own connection is unusable."""
    from threading import Thread
    path = tmp_path / "demo.db"
    monkeypatch.setattr(config, "DEMO_DB_PATH", path)
    monkeypatch.setattr(sys, "argv", ["app.py", "--demo"])
    demo.load(path)
    page = AppTest.from_file(str(config.ROOT / "app.py"), default_timeout=30).run()
    # Keep the first thread's id in use, so the click cannot be given the same one.
    worker = Thread(target=lambda: page.button(key="yes-sample-01").click().run())
    worker.start(); worker.join()
    assert not page.exception and page.success[0].value == "Reply sent."


def test_vendor_text_is_escaped_in_the_cards():
    from quote_agent import ui
    bad = '<img src=x onerror=alert(1)><script>x</script>"\'>'
    row = {k: bad for k in ("vendor", "item", "price", "quantity", "delivery_date", "terms")}
    out = ui.quote_cards([{**row, "flags": [bad]}])
    assert "<img" not in out and "<script" not in out and out.count("&lt;img") == 7
    assert "Missing" in ui.quote_cards([{**dict.fromkeys(row), "flags": []}])
