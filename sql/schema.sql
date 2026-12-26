-- Star schema for job vacancies (PostgreSQL). Safe to run repeatedly (IF NOT EXISTS).
-- Dimensions use surrogate IDs + a UNIQUE natural key, which makes upserts idempotent.

CREATE TABLE IF NOT EXISTS dim_locations (
    location_id   INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    country       TEXT    NOT NULL,
    country_code  CHAR(2),                       -- ISO-3166 alpha-2; NULL for "Online"/"International"
    region        TEXT    NOT NULL DEFAULT 'Unknown',  -- one of 14 Uzbek regions, 'Outside Uzbekistan' or 'Unknown'
    city          TEXT    NOT NULL                -- city, district or landmark as named in the post
);
-- Migration: older warehouses had no region and were unique on (country, city).
ALTER TABLE dim_locations ADD COLUMN IF NOT EXISTS region TEXT NOT NULL DEFAULT 'Unknown';
ALTER TABLE dim_locations DROP CONSTRAINT IF EXISTS uq_dim_locations;
CREATE UNIQUE INDEX IF NOT EXISTS uq_dim_locations_region_city ON dim_locations (country, region, city);

CREATE TABLE IF NOT EXISTS dim_occupations (
    occupation_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occupation_key   TEXT NOT NULL UNIQUE,       -- normalized: lower-case, trimmed
    occupation_name  TEXT NOT NULL               -- most common original spelling
);

CREATE TABLE IF NOT EXISTS dim_skills (
    skill_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    skill_key   TEXT NOT NULL UNIQUE,            -- "python" == "Python" == "PYTHON."
    skill_name  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_channels (
    channel_id      INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    channel_key     TEXT NOT NULL UNIQUE,        -- source chat_id, or 'unknown'
    channel_name    TEXT NOT NULL,
    channel_handle  TEXT,                        -- Telegram @handle, without the @
    platform        TEXT NOT NULL CHECK (platform IN ('Telegram', 'Other', 'Unknown')),
    member_count    INTEGER                      -- snapshot from channels.csv
);

CREATE TABLE IF NOT EXISTS dim_fields (
    field_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    field_name  TEXT NOT NULL UNIQUE             -- broad professional field: IT, Business, Healthcare...
);

CREATE TABLE IF NOT EXISTS fact_jobs (
    job_id                    INTEGER PRIMARY KEY,          -- source jobs.id (natural key)
    message_id                BIGINT,
    location_id               INTEGER NOT NULL REFERENCES dim_locations (location_id),
    occupation_id             INTEGER NOT NULL REFERENCES dim_occupations (occupation_id),  -- primary occupation
    channel_id                INTEGER NOT NULL REFERENCES dim_channels (channel_id),        -- where it was posted
    field_id                  INTEGER NOT NULL REFERENCES dim_fields (field_id),            -- broad professional field
    field_source              TEXT,                         -- text the field was derived from; NULL for Other/Unknown
    job_name                  TEXT,
    company_name              TEXT,
    job_type                  TEXT NOT NULL,
    input_language            CHAR(2),
    requirements_count        INTEGER NOT NULL DEFAULT 0,   -- all stated requirements, incl. unreadable ones
    salary_raw                TEXT,                         -- original text, for traceability
    salary_status             TEXT NOT NULL CHECK (salary_status IN ('parsed', 'negotiable', 'missing', 'unparsed')),
    salary_currency_original  CHAR(3),
    salary_period             TEXT,
    salary_min_uzs            NUMERIC(14, 0),               -- monthly, UZS
    salary_max_uzs            NUMERIC(14, 0),
    salary_uzs                NUMERIC(14, 0) NOT NULL,      -- midpoint, or imputed
    is_salary_imputed         BOOLEAN NOT NULL,
    salary_imputation_method  TEXT CHECK (salary_imputation_method IN ('occupation_mean', 'global_mean')),
    full_address              TEXT,
    is_remote_work            BOOLEAN NOT NULL,
    is_active                 BOOLEAN NOT NULL,
    created_at                DATE NOT NULL,                -- YYYY-MM-DD
    loaded_at                 TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Migration for warehouses created before channels / fields were added (no-op on new ones).
INSERT INTO dim_channels (channel_key, channel_name, platform)
VALUES ('unknown', 'Unknown', 'Unknown') ON CONFLICT (channel_key) DO NOTHING;
ALTER TABLE fact_jobs ADD COLUMN IF NOT EXISTS channel_id INTEGER REFERENCES dim_channels (channel_id);
ALTER TABLE fact_jobs ADD COLUMN IF NOT EXISTS requirements_count INTEGER NOT NULL DEFAULT 0;
UPDATE fact_jobs SET channel_id = (SELECT channel_id FROM dim_channels WHERE channel_key = 'unknown')
WHERE channel_id IS NULL;
ALTER TABLE fact_jobs ALTER COLUMN channel_id SET NOT NULL;

INSERT INTO dim_fields (field_name) VALUES ('Unknown') ON CONFLICT (field_name) DO NOTHING;
ALTER TABLE fact_jobs ADD COLUMN IF NOT EXISTS field_id INTEGER REFERENCES dim_fields (field_id);
ALTER TABLE fact_jobs ADD COLUMN IF NOT EXISTS field_source TEXT;
UPDATE fact_jobs SET field_id = (SELECT field_id FROM dim_fields WHERE field_name = 'Unknown')
WHERE field_id IS NULL;
ALTER TABLE fact_jobs ALTER COLUMN field_id SET NOT NULL;

-- Bridge (junction) tables: many-to-many between vacancies and skills / occupations.
CREATE TABLE IF NOT EXISTS bridge_job_skills (
    job_id    INTEGER NOT NULL REFERENCES fact_jobs (job_id) ON DELETE CASCADE,
    skill_id  INTEGER NOT NULL REFERENCES dim_skills (skill_id),
    PRIMARY KEY (job_id, skill_id)
);

CREATE TABLE IF NOT EXISTS bridge_job_occupations (
    job_id         INTEGER NOT NULL REFERENCES fact_jobs (job_id) ON DELETE CASCADE,
    occupation_id  INTEGER NOT NULL REFERENCES dim_occupations (occupation_id),
    PRIMARY KEY (job_id, occupation_id)
);

-- Indexes on foreign keys / common filters (PKs are indexed automatically).
CREATE INDEX IF NOT EXISTS ix_fact_jobs_location   ON fact_jobs (location_id);
CREATE INDEX IF NOT EXISTS ix_fact_jobs_occupation ON fact_jobs (occupation_id);
CREATE INDEX IF NOT EXISTS ix_fact_jobs_channel    ON fact_jobs (channel_id);
CREATE INDEX IF NOT EXISTS ix_fact_jobs_field      ON fact_jobs (field_id);
CREATE INDEX IF NOT EXISTS ix_fact_jobs_created_at ON fact_jobs (created_at);
CREATE INDEX IF NOT EXISTS ix_bridge_skills_skill  ON bridge_job_skills (skill_id);
CREATE INDEX IF NOT EXISTS ix_bridge_occ_occ       ON bridge_job_occupations (occupation_id);
