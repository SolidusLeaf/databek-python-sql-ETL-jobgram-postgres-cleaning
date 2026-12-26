"""Run the ETL: CSV files -> clean star schema -> PostgreSQL.

Usage:
    python run_pipeline.py             # full run (needs DB credentials in .env)
    python run_pipeline.py --no-load   # extract + transform only, writes the quality report
"""
import argparse
import json
import logging

from etl import config
from etl.extract import extract_all
from etl.transform import transform_all


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-load", action="store_true", help="skip the database load step")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    raw = extract_all()                     # E
    tables, report = transform_all(raw)     # T

    report["exchange_rates"] = {"source": "Central Bank of Uzbekistan (cbu.uz)",
                                "date": config.RATES_DATE, "to_uzs": config.EXCHANGE_RATES_TO_UZS}
    if not args.no_load:
        from etl.load import load_all       # imported lazily: --no-load works without psycopg2
        report["db_row_counts"] = load_all(tables)   # L

    config.REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    logging.info("Quality report written to %s", config.REPORT_PATH)


if __name__ == "__main__":
    main()
