"""Run the 15 sample emails through Groq and report field accuracy.

python -m evals.run_eval      needs only GROQ_API_KEY; sends no email
"""
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import groq

from evals.score import score_email
from quote_agent import config
from quote_agent.checks import FIELDS
from quote_agent.extract import ExtractionError, extract, make_client

OUT = config.ROOT / "evals" / "results.json"


def patient_extract(client, sample, tries=20):
    """Wait out per-minute limits. Give up on a daily limit, which asks for a long wait."""
    for left in range(tries, 0, -1):
        try:
            return extract(client, sample["from"], sample["subject"], sample["body"])
        except groq.RateLimitError as e:
            wait = float(e.response.headers.get("retry-after") or 10)
            if left == 1 or wait > 90:
                raise config.ConfigError(f"Groq limit reached; it asks to wait {wait:.0f} seconds.") from None
            time.sleep(wait + 1)


def run_one(client, sample):
    try:
        is_quote, quotes = patient_extract(client, sample)
        error = ""
    except ExtractionError as e:  # counts as wrong, not skipped
        is_quote, quotes, error = None, [], str(e)
    return {"id": sample["id"], "tests": sample["tests"], "error": error,
            "removed_by_check": sum(len(q.unverified) for q in quotes),
            **score_email(sample["expected"], is_quote, quotes)}


def main():
    samples = json.loads(config.SAMPLES_PATH.read_text())
    client = make_client(max_retries=0)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda s: run_one(client, s), samples))
    fields = [f for r in results for f in r["fields"]]
    totals = Counter(f["outcome"] for f in fields)
    blank = [f for f in fields if not f["expected"]]
    report = {
        "date": date.today().isoformat(), "model": config.model(), "emails": len(samples),
        "fields_correct": totals["correct"], "fields_total": len(fields),
        "missed": totals["missed"], "wrong": totals["wrong"], "invented": totals["invented"],
        "blank_when_not_stated": [sum(f["outcome"] == "correct" for f in blank), len(blank)],
        "quote_or_not_correct": sum(r["type_correct"] for r in results),
        "extra_rows": sum(r["extra_rows"] for r in results),
        "removed_by_check": sum(r["removed_by_check"] for r in results),
        "by_field": {n: [sum(f["outcome"] == "correct" for f in fields if f["field"] == n),
                         sum(f["field"] == n for f in fields)] for n in FIELDS},
        "results": results}
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"{report['model']}, {report['emails']} sample emails")
    print(f"Fields correct: {totals['correct']}/{len(fields)} ({totals['correct'] / len(fields):.1%})")
    print(f"Missed: {totals['missed']}  Wrong: {totals['wrong']}  Invented: {totals['invented']}")
    print("Left blank when the email does not say: {}/{}".format(*report["blank_when_not_stated"]))
    print(f"Quote or not a quote: {report['quote_or_not_correct']}/{len(samples)}  Extra rows: {report['extra_rows']}"
          f"  Values removed by the copy check: {report['removed_by_check']}")
    for name, (good, total) in report["by_field"].items():
        print(f"  {name:14}{good}/{total}")
    for r in results:
        for f in r["fields"]:
            if f["outcome"] != "correct":
                print(f"{r['id']} row {f['row'] + 1} {f['field']}: {f['outcome']}"
                      f" | expected {f['expected']!r} | got {f['actual']!r}")
        if r["error"] or not r["type_correct"]:
            print(f"{r['id']}: {r['error'] or 'wrong email type'}")


if __name__ == "__main__":
    try:
        main()
    except config.ConfigError as e:
        sys.exit(f"Setup problem: {e}")
