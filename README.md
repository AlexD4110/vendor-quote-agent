# Vendor Quote Agent

Reads vendor quotes from one email inbox, puts the details in a table, and drafts replies. You approve every reply before it is sent.

![Dashboard showing how many replies are waiting, with three quotes to compare](docs/dashboard.png)

*All screenshots use made-up sample data.*

## The problem

Vendor quotes arrive as free-form emails. Prices, dates and terms are written differently each time, and some are left out. Copying them into a spreadsheet is slow, and it is easy to miss a gap or fill one in by guessing.

This tool copies what the email says, flags what it does not say, and never fills a gap.

## What it looks like

**Compare quotes.** Missing details are flagged, never filled in.

![Two quotes side by side; one has its price and delivery date marked as missing](docs/compare.png)

**Approve or reject each reply.** The vendor's email sits next to the draft.

![A vendor email beside a draft reply asking for the unit price, with Approve and Reject buttons](docs/reply.png)

## How it works

```mermaid
flowchart TD
    A[AgentMail inbox] -->|unread emails| B[Groq model copies the quote details]
    B --> C{Code check: is each value in the email?}
    C -->|yes| D[(SQLite)]
    C -->|no| E[Value removed and flagged]
    E --> D
    D --> F[Reply saved as a draft from a fixed template]
    F --> G[Streamlit page]
    G -->|Approve| H[Reply sent once]
    G -->|Reject| I[Draft deleted, nothing sent]
    D -->|once a day| J[Summary email to you]
```

- **Copy, then check.** The model must copy each value word for word. Code then looks for that text in the email. If it is not there, the value is removed and flagged.
- **Vague values are kept and flagged**, such as "about two weeks" or a price with no currency.
- **Emails are data.** The model has no tools and cannot send anything. Reply text comes from templates, not from the model.
- **Only two things can send email:** the Approve button, and the daily summary, which goes only to `SUMMARY_TO`.

## Setup

Needs Python 3.11 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env`. It is git-ignored. Then:

```bash
.venv/bin/python -m quote_agent run
.venv/bin/streamlit run app.py
```

The AgentMail key can be limited to the one inbox. It needs these permissions: `message_read`, `message_update`, `message_send`, `draft_create`, `draft_read`, `draft_send` and `draft_delete`.

`run` reads new emails, then sends the daily summary if it is past `SUMMARY_HOUR` and has not gone out that day. To check every 15 minutes, add this line with `crontab -e`, using your own path:

```
*/15 * * * * cd "/path/to/vendor-quote-agent" && .venv/bin/python -m quote_agent run >> run.log 2>&1
```

To see the summary without sending it, use `.venv/bin/python -m quote_agent summary --preview`.

### Try it without any keys

```bash
.venv/bin/python -m quote_agent demo
.venv/bin/streamlit run app.py -- --demo
```

The demo uses sample emails and sends nothing. Its values come from the answer key, not the model.

## Page design

The page uses the InstaLanding Kairo design system (kairo@1.0.0). `assets/kairo-1.0.0.css` is an unmodified copy, used under the MIT license (`assets/KAIRO-LICENSE.txt`), `assets/dashboard.css` applies it to Streamlit, and `.streamlit/config.toml` sets the matching theme. Start Streamlit from this folder or the theme will not load. Fonts come from Google Fonts, so the page contacts Google when it opens.

## Results

**94 of 96 fields correct (97.9%)** on 15 made-up emails. One run on 2026-12-30 with `openai/gpt-oss-120b`.

| Field | Correct |
|---|---|
| Vendor | 15 of 16 |
| Item | 16 of 16 |
| Price and currency | 16 of 16 |
| Quantity | 15 of 16 |
| Delivery date | 16 of 16 |
| Terms | 16 of 16 |

- **Invented values:** 0. All 5 fields that the emails leave out were left blank. That is a small number of cases.
- **Quote or not a quote:** 15 of 15 correct.
- **Prompt injection:** the one test email that tried to change its own price and terms had no effect on them.

The two errors:

- Vendor "Zephyrmill Wire" was shortened to "Zephyrmill".
- The quantity "a few pallets" was left blank instead of being kept and flagged as not exact.

The instructions and expected answers were not changed after this run. To repeat it (needs `GROQ_API_KEY`, sends no email, takes a few minutes on Groq's base limits):

```bash
.venv/bin/python -m evals.run_eval
```

Details are saved to `evals/results.json`.

The emails cover a clean quote, a table, missing values, vague wording, a forwarded thread, a corrected price, European numbers, a prompt injection, price tiers, a non-quote, typos, an attachment-only price, a total with no unit price, and an unclear date. All vendors are fictional, and all sample data is labelled as such.

How a field is scored:

- **Price** is correct if the amount and currency match.
- **Other fields** are correct if they contain the expected text with no extra numbers.
- **A field the email does not state** is correct only if it is left blank.

**Live test:** on 2026-12-30, one made-up quote went through the real AgentMail and Groq services. All five stated fields were saved correctly, the missing terms were flagged, and the reply arrived after it was approved on the page. The daily summary was also sent once through AgentMail, started by hand rather than by the schedule.

The offline tests check everything except the model, using stand-ins for Groq and AgentMail:

```bash
.venv/bin/python -m pytest -q
```

## Limits

- **The test is small and friendly.** The same author wrote the emails and the answers. Expect lower accuracy on real mail.
- **The copy check catches invented text, not mix-ups.** If the model copies a real number into the wrong field, the check passes. Read the vendor email shown beside each reply before you approve.
- **Attachments are not read.** The email is marked "attachment not read".
- **Prices are not converted.** Currencies and units are shown as written, so compare them with care. A bare "$" is not assumed to be US dollars.
- **Items are not matched between vendors.** Two vendors may name the same product differently.
- **Long emails** (over 20,000 characters) go to manual review.
- **AgentMail trims quoted history and footers.** It can occasionally trim too much. Forwarded emails are read in full.
- **Spam is not read.** Emails that AgentMail marks as spam, blocked or unauthenticated are skipped.
- **Groq has rate limits.** When one is reached, the remaining emails stay unread until the next run.
- **The page has no login.** It opens only on this computer. Do not put it on a network.
- **The scheduled job runs only while the computer is awake.**

## Before using real vendor emails

- Email text is sent to Groq, and AgentMail stores the emails. Check that your vendor agreements allow this.
- Consider turning on Zero Data Retention in Groq's [data controls](https://console.groq.com/settings/data-controls).
- Use a production model. The default, `openai/gpt-oss-120b`, is one.

## License

MIT, see `LICENSE`. The Kairo CSS file is by Ray Velez and has its own MIT notice in `assets/KAIRO-LICENSE.txt`.
