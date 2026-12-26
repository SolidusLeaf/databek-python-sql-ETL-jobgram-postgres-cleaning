"""Central configuration: file paths, exchange rates, DB credentials (from env)."""
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")   # before anything below reads the environment
DATA_DIR = Path(os.getenv("DATA_DIR", PROJECT_ROOT / "data" / "public"))   # copy without personal data
REPORT_PATH = PROJECT_ROOT / "reports" / "quality_report.json"

# Source files the pipeline reads (others in the dataset are not part of this task).
SOURCE_FILES = {
    "jobs": "jobs.csv",
    "locations": "job_locations.csv",
    "occupations": "occupations.csv",
    "skills": "requirement_skills.csv",
    "channels": "channels.csv",
    "keywords": "search_keywords.csv",   # helps to classify the professional field
    "messages": "messages.csv",      # links a job to the channel it was posted in
}
# Read only these columns (messages.csv also holds large post texts we don't need).
SOURCE_COLUMNS = {"messages": ["id", "chat_id", "created_at"]}

# Target currency + official Central Bank of Uzbekistan (cbu.uz) rates.
# Rates published 2024-11-29, i.e. in effect on 2024-12-01 (last day in the dataset).
TARGET_CURRENCY = "UZS"
RATES_DATE = "2024-11-29"
EXCHANGE_RATES_TO_UZS = {
    "UZS": 1.0,
    "USD": 12865.05,
    "EUR": 13550.76,
    "RUB": 116.73,
    "KZT": 24.97,
}

# Pay-period -> monthly multipliers (26 working days, 8h/day, 4.33 weeks/month).
PERIOD_TO_MONTHLY = {"month": 1, "day": 26, "week": 4.33, "hour": 208}

# Monthly UZS values outside this band are treated as parse noise (ages, %, phone digits...).
SALARY_MIN_UZS = 300_000
SALARY_MAX_UZS = 200_000_000

# Occupations need at least this many known salaries to be used for imputation.
MIN_SALARIES_FOR_OCCUPATION_MEAN = 3


def get_db_params() -> dict:
    """Read PostgreSQL credentials from environment / .env (never hardcoded)."""
    missing = [k for k in ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD") if not os.getenv(k)]
    if missing:
        raise RuntimeError(f"Missing DB env vars: {missing}. Copy .env.example to .env and fill it.")
    return {
        "host": os.getenv("PGHOST"),
        "port": int(os.getenv("PGPORT", "5432")),
        "dbname": os.getenv("PGDATABASE"),
        "user": os.getenv("PGUSER"),
        "password": os.getenv("PGPASSWORD"),
        "sslmode": os.getenv("PGSSLMODE", "prefer"),
    }
