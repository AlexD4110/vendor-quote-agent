"""python -m quote_agent run | summary --preview | demo"""
import argparse
import sys

from . import config, db


def main() -> int:
    parser = argparse.ArgumentParser(prog="quote_agent")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="read new emails, then send the daily summary if it is due")
    summary = sub.add_parser("summary", help="print the summary without sending it")
    summary.add_argument("--preview", action="store_true", required=True)
    sub.add_parser("demo", help="fill demo.db with the sample emails (no keys, nothing sent)")
    args = parser.parse_args()

    if args.command == "demo":
        from .demo import load
        load()
        print("Sample data loaded. Now run: streamlit run app.py -- --demo")
        return 0
    conn = db.connect(config.DB_PATH)
    if args.command == "summary":
        from .summary import build
        print("\n\n".join(build(conn)))
        return 0

    from .extract import make_client
    from .mail import Mailbox
    from .pipeline import poll
    from .summary import send_if_due
    config.need("SUMMARY_TO")
    mailbox = Mailbox()
    print(f"{poll(conn, mailbox, make_client())} emails processed.")
    print(send_if_due(conn, mailbox))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except config.ConfigError as e:
        sys.exit(f"Setup problem: {e}")
