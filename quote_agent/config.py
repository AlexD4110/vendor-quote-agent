"""Settings, read from .env. Nothing here is ever printed or logged."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DB_PATH = ROOT / "quotes.db"
DEMO_DB_PATH = ROOT / "demo.db"
SAMPLES_PATH = ROOT / "evals" / "emails.json"


class ConfigError(RuntimeError):
    pass


def need(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set. Add it to .env (see .env.example).")
    return value


def model() -> str:
    return os.getenv("GROQ_MODEL", "").strip() or "openai/gpt-oss-120b"


def signature() -> str:
    return os.getenv("REPLY_SIGNATURE", "").strip() or "Purchasing"


def summary_hour() -> int:
    raw = os.getenv("SUMMARY_HOUR", "").strip() or "17"
    if not raw.isdigit() or int(raw) > 23:
        raise ConfigError("SUMMARY_HOUR must be a whole number from 0 to 23.")
    return int(raw)
