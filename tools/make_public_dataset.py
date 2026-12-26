"""Build data/public from the original CSVs (data/dataset), without personal data.

1. Only the files and columns the pipeline reads are copied. Contact lists, bot users, post texts
   and job descriptions stay out.
2. Phone numbers, e-mails and @handles left in the free text are masked with "x".

Run from the project root: python tools/make_public_dataset.py
"""
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
SOURCE, TARGET = ROOT / "data" / "dataset", ROOT / "data" / "public"

COLUMNS = {
    "jobs.csv": ["id", "is_job_vacancy", "message_id", "job_name", "company_name", "job_type", "job_salary",
                 "input_language", "is_active", "created_at"],
    "job_locations.csv": ["id", "job_id", "country_code", "country", "city", "full_address", "is_remote_work"],
    "occupations.csv": ["id", "job_id", "occupation"],
    "requirement_skills.csv": ["id", "job_id", "skill"],
    "search_keywords.csv": ["id", "job_id", "keyword"],
    "channels.csv": ["id", "chat_id", "username", "title", "member_count"],
    "messages.csv": ["id", "chat_id", "created_at"],
}
FREE_TEXT = ["job_name", "company_name", "job_salary", "city", "full_address", "occupation", "skill", "keyword"]

# Phones: "+" and 9+ digits, 998 + 9 digits, or a 9-digit local number with an operator code.
# Numbers that end in 000 are salaries, not phones ("300 000 000").
SEP = r"[ \-()./]{0,2}"
PHONE = re.compile(
    rf"\+\(?\d(?:{SEP}\d){{8,14}}"
    rf"|(?<!\d)998(?:{SEP}\d){{9}}(?!\d)"
    rf"|(?<![\d.,])\(?(?:20|33|50|55|61|62|6[5-7]|69|7\d|88|9[0-57-9])\)?{SEP}(?!\d*000(?!\d))\d{{3}}[ \-.]?\d\d[ \-.]?\d\d(?![\d.,]?\d)")
EMAIL_OR_HANDLE = re.compile(r"[\w.+-]*@[A-Za-z][\w.-]{2,}")


def mask(text: str) -> str:
    text = PHONE.sub(lambda m: re.sub(r"\d", "x", m.group()), text)
    return EMAIL_OR_HANDLE.sub(lambda m: re.sub(r"[^@.]", "x", m.group()), text)


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    for name, columns in COLUMNS.items():
        df = pd.read_csv(SOURCE / name, dtype=str, keep_default_na=False, encoding="utf-8-sig", usecols=columns)[columns]
        masked = 0
        for col in set(FREE_TEXT) & set(columns):
            clean = df[col].map(mask)
            masked += int((clean != df[col]).sum())
            df[col] = clean
        df.to_csv(TARGET / name, index=False, encoding="utf-8-sig", lineterminator="\n")
        print(f"{name:24} {len(df):7} rows, {masked} values masked")


if __name__ == "__main__":
    main()
