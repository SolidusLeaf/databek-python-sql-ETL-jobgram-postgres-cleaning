"""Load: write star-schema frames into PostgreSQL, idempotently.

Idempotency = every insert is an UPSERT on a natural key (ON CONFLICT), and
bridge rows of loaded jobs are replaced, so re-running never duplicates rows.
Everything runs in ONE transaction: either the whole load succeeds or nothing changes.
"""
import logging

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from . import config

log = logging.getLogger(__name__)
SCHEMA_SQL = (config.PROJECT_ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")

FACT_COLUMNS = [
    "job_id", "message_id", "location_id", "occupation_id", "channel_id", "field_id", "field_source", "job_name", "company_name",
    "job_type", "input_language", "requirements_count", "salary_raw", "salary_status", "salary_currency_original",
    "salary_period", "salary_min_uzs", "salary_max_uzs", "salary_uzs", "is_salary_imputed",
    "salary_imputation_method", "full_address", "is_remote_work", "is_active", "created_at",
]


def to_rows(df: pd.DataFrame, columns: list) -> list:
    """DataFrame -> list of tuples with plain Python types (NaN/NA -> None) for psycopg2."""
    clean = df[columns].astype(object).where(df[columns].notna(), None)
    return list(clean.itertuples(index=False, name=None))


def upsert_dimension(cur, table: str, df: pd.DataFrame, key_cols: list, attr_cols: list, id_col: str) -> dict:
    """Insert new members / update attributes, then return {natural_key: surrogate_id}."""
    cols = key_cols + attr_cols
    # No attributes besides the key: write the key onto itself, so the statement stays valid.
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in attr_cols or key_cols)
    sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES %s "
           f"ON CONFLICT ({', '.join(key_cols)}) DO UPDATE SET {updates}")
    execute_values(cur, sql, to_rows(df, cols), page_size=5000)

    cur.execute(f"SELECT {id_col}, {', '.join(key_cols)} FROM {table}")
    if len(key_cols) == 1:
        return {row[1]: row[0] for row in cur.fetchall()}
    return {tuple(row[1:]): row[0] for row in cur.fetchall()}


def replace_bridge(cur, table: str, df: pd.DataFrame, id_col: str, job_ids: list) -> None:
    """Delete old links of the loaded jobs, insert current ones (handles changed skill lists)."""
    cur.execute(f"DELETE FROM {table} WHERE job_id = ANY(%s)", (job_ids,))
    execute_values(cur, f"INSERT INTO {table} (job_id, {id_col}) VALUES %s ON CONFLICT DO NOTHING",
                   to_rows(df, ["job_id", id_col]), page_size=10000)


def load_all(tables: dict) -> dict:
    """Create schema if needed, upsert all tables, return final row counts."""
    conn = psycopg2.connect(**config.get_db_params())
    try:
        with conn, conn.cursor() as cur:  # `with conn` = commit on success, rollback on error
            cur.execute(SCHEMA_SQL)

            # 1) Dimensions first (facts reference them) -> natural key to surrogate ID maps.
            loc_ids = upsert_dimension(cur, "dim_locations", tables["dim_locations"],
                                       ["country", "region", "city"], ["country_code"], "location_id")
            occ_ids = upsert_dimension(cur, "dim_occupations", tables["dim_occupations"],
                                       ["occupation_key"], ["occupation_name"], "occupation_id")
            skill_ids = upsert_dimension(cur, "dim_skills", tables["dim_skills"],
                                         ["skill_key"], ["skill_name"], "skill_id")
            channel_ids = upsert_dimension(cur, "dim_channels", tables["dim_channels"], ["channel_key"],
                                           ["channel_name", "channel_handle", "platform", "member_count"],
                                           "channel_id")
            field_ids = upsert_dimension(cur, "dim_fields", tables["dim_fields"], ["field_name"], [], "field_id")

            # 2) Fact: swap natural keys for foreign-key IDs, then upsert on job_id.
            fact = tables["fact_jobs"].copy()
            fact["location_id"] = [loc_ids[k] for k in zip(fact["country"], fact["region"], fact["city"])]
            fact["occupation_id"] = fact["occupation_key"].map(occ_ids)
            fact["channel_id"] = fact["channel_key"].map(channel_ids)
            fact["field_id"] = fact["field_name"].map(field_ids)
            updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in FACT_COLUMNS if c != "job_id")
            execute_values(
                cur,
                f"INSERT INTO fact_jobs ({', '.join(FACT_COLUMNS)}) VALUES %s "
                f"ON CONFLICT (job_id) DO UPDATE SET {updates}, loaded_at = now()",
                to_rows(fact, FACT_COLUMNS), page_size=5000,
            )

            # 3) Bridges: vacancy <-> skills / occupations.
            job_ids = fact["job_id"].astype(int).tolist()
            skills = tables["bridge_job_skills"].assign(skill_id=lambda d: d["skill_key"].map(skill_ids))
            occs = tables["bridge_job_occupations"].assign(occupation_id=lambda d: d["occupation_key"].map(occ_ids))
            replace_bridge(cur, "bridge_job_skills", skills, "skill_id", job_ids)
            replace_bridge(cur, "bridge_job_occupations", occs, "occupation_id", job_ids)

            # 4) Cleaning rules may change between runs: drop dimension rows no vacancy uses any more.
            for table, id_col, used_in in (
                    ("dim_locations", "location_id", ["fact_jobs"]),
                    ("dim_skills", "skill_id", ["bridge_job_skills"]),
                    ("dim_occupations", "occupation_id", ["fact_jobs", "bridge_job_occupations"])):
                unused = " AND ".join(f"NOT EXISTS (SELECT 1 FROM {t} u WHERE u.{id_col} = d.{id_col})" for t in used_in)
                cur.execute(f"DELETE FROM {table} d WHERE {unused}")

            counts = {}
            for t in ("dim_locations", "dim_occupations", "dim_skills", "dim_channels", "dim_fields", "fact_jobs",
                      "bridge_job_skills", "bridge_job_occupations"):
                cur.execute(f"SELECT COUNT(*) FROM {t}")
                counts[t] = cur.fetchone()[0]
        log.info("Load committed. Row counts: %s", counts)
        return counts
    finally:
        conn.close()
