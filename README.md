# Jobgram ETL → PostgreSQL Star Schema

A Python ETL pipeline that turns the messy `jobgram_org_2025` CSV export (Telegram job posts from Uzbekistan)
into a clean, integrated data warehouse in **PostgreSQL**, modeled as a **star schema**.

```
CSV files ──► Extract ──► Transform (clean + enrich) ──► Load (idempotent upsert) ──► PostgreSQL
```

## Project structure

| Path | Purpose |
|---|---|
| `analysis.sql` | Business analysis queries (Task 2), results in [Business analysis](#business-analysis-task-2) |
| `run_pipeline.py` | Entry point: runs extract → transform → load, writes the quality report |
| `etl/config.py` | Paths, exchange rates, thresholds, DB credentials (read from env) |
| `etl/extract.py` | Reads the 7 source CSVs as raw strings |
| `etl/text_utils.py` | Encoding repair, placeholder/corruption detection, normalization keys |
| `etl/salary.py` | Free-text salary parser → monthly min/max in UZS |
| `etl/fields.py` | Keyword rules that assign a vacancy to a professional field |
| `etl/regions.py` | Place names of Uzbekistan mapped to its 14 regions |
| `etl/transform.py` | Cleans locations, occupations, skills, channels, jobs; imputes salaries; builds star-schema frames |
| `etl/load.py` | Creates schema, upserts dimensions → fact → bridges in a single transaction |
| `sql/schema.sql` | DDL of the warehouse (PK, FK, UNIQUE, CHECK, indexes) |
| `sql/example_queries.sql` | Sample analytics queries |
| `tests/` | Unit tests for the cleaning rules |
| `reports/quality_report.json` | Generated on every run: counts of every cleaning decision |
| `data/public/` | The 7 source CSVs the pipeline reads, without personal data (see [below](#dataset-and-personal-data)) |
| `tools/make_public_dataset.py` | Builds `data/public/` from the original export |

## How to run

Requirements: Python 3.10+, and either Docker or an existing PostgreSQL / Azure Database for PostgreSQL.

```powershell
# 1. Install dependencies
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 2. Configure credentials (never hardcoded; .env is git-ignored)
copy .env.example .env          # Linux/macOS: cp .env.example .env
#    then edit .env -> PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD (+ PGSSLMODE=require for Azure)

# 3. Start a local PostgreSQL (skip if you use your own server)
docker compose up -d

# 4. Run the pipeline (safe to run any number of times)
python run_pipeline.py

# Optional
python run_pipeline.py --no-load   # transform only, writes reports/quality_report.json
python -m pytest                   # run unit tests
```

The schema is created automatically on the first run (`CREATE TABLE IF NOT EXISTS`).

## Dataset and personal data

The original `jobgram_org_2025` export contains personal data, so it is **not** in this repository:

| Original file | Personal data |
|---|---|
| `contact_informations.csv` | about 26,000 phone numbers, also Telegram accounts and e-mails |
| `messages.csv` | full post texts, thousands of them with phone numbers |
| `users.csv` | names, phone numbers and login codes of 10 bot users |

The pipeline does not need any of this. `data/public/` holds only the files and columns it reads. Phone numbers, e-mails
and @handles found in the remaining free text (10 values) are masked with `x`. `tools/make_public_dataset.py` does this.
The pipeline gives **the same row counts and quality report** with both versions.

Masking is based on patterns, so a person's name written in free text (for example in an address) could still remain.

To run on the original files, put them in `data/dataset/` (git-ignored) and set `DATA_DIR=data/dataset` in `.env`.

## Schema (star schema)

```mermaid
erDiagram
    dim_locations   ||--o{ fact_jobs : "location_id"
    dim_occupations ||--o{ fact_jobs : "occupation_id (primary)"
    dim_channels    ||--o{ fact_jobs : "channel_id"
    dim_fields      ||--o{ fact_jobs : "field_id"
    fact_jobs       ||--o{ bridge_job_skills : "job_id"
    dim_skills      ||--o{ bridge_job_skills : "skill_id"
    fact_jobs       ||--o{ bridge_job_occupations : "job_id"
    dim_occupations ||--o{ bridge_job_occupations : "occupation_id"

    fact_jobs {
        int job_id PK "source jobs.id"
        bigint message_id
        int location_id FK
        int occupation_id FK
        int channel_id FK
        int field_id FK
        text field_source
        text job_name
        text company_name
        text job_type
        char input_language
        int requirements_count "all stated, incl. unreadable"
        text salary_raw
        text salary_status "parsed|negotiable|missing|unparsed"
        char salary_currency_original
        text salary_period "month|day|week|hour"
        numeric salary_min_uzs
        numeric salary_max_uzs
        numeric salary_uzs "midpoint or imputed"
        bool is_salary_imputed
        text salary_imputation_method
        text full_address
        bool is_remote_work
        bool is_active
        date created_at "YYYY-MM-DD"
        timestamptz loaded_at
    }
    dim_locations {
        int location_id PK
        text country "UNIQUE(country, region, city)"
        char country_code
        text region "14 regions|Outside Uzbekistan|Unknown"
        text city
    }
    dim_occupations {
        int occupation_id PK
        text occupation_key UK
        text occupation_name
    }
    dim_fields {
        int field_id PK
        text field_name UK
    }
    dim_channels {
        int channel_id PK
        text channel_key UK "source chat_id"
        text channel_name
        text channel_handle
        text platform "Telegram|Other|Unknown"
        int member_count
    }
    dim_skills {
        int skill_id PK
        text skill_key UK
        text skill_name
    }
    bridge_job_skills {
        int job_id PK, FK
        int skill_id PK, FK
    }
    bridge_job_occupations {
        int job_id PK, FK
        int occupation_id PK, FK
    }
```

| Table | Grain | Rows |
|---|---|---|
| `fact_jobs` | one vacancy | 22,616 |
| `dim_locations` | one (country, region, city) | 336 |
| `dim_occupations` | one normalized occupation | 5,618 |
| `dim_skills` | one normalized skill | 18,150 |
| `dim_channels` | one channel (+ an `Unknown` member) | 26 |
| `dim_fields` | one professional field (12 fields + `Other`, `Unknown`) | 14 |
| `bridge_job_skills` | one (vacancy, skill) link | 40,395 |
| `bridge_job_occupations` | one (vacancy, occupation) link | 24,170 |

* **Fact ↔ skills** is many-to-many, so it goes through the bridge table `bridge_job_skills`.
* A vacancy can list several occupations. `fact_jobs.occupation_id` holds the **primary** one (listed first),
  used for salary imputation and simple joins. `bridge_job_occupations` keeps all of them.

## Data cleaning & enrichment

### Data quality problems found
* **Lost Cyrillic text**: Russian/Uzbek-Cyrillic text was saved as literal `?` characters
  (`"?????? ????"`). It cannot be recovered. Values that are mostly `?` are treated as missing.
* **Mojibake**: Windows-1252 bytes decoded as the DOS code page (cp437): `soÆm` → `so'm`, `2.5û3.5` → `2.5-3.5`,
  `3500Ç` → `3500€`, HTML entities (`O&#39;zbekiston`). These are repaired by a character map.
* **Placeholders**: `NULL`, `N/A`, `Not specified`, `-`, `Belgilanmagan`… → NULL.
* **Free-text salaries** in many formats, currencies, and pay periods (see below).
* **Inconsistent spellings**: `O'zbekiston / Uzbekistan / Ozbekiston`, `Tashkent / Toshkent shahri`, `Python / python`.

### Salary standardization (all values → monthly UZS)
Steps for each `job_salary` value (`etl/salary.py`):
1. **Repair text** (mojibake, apostrophes).
2. **Detect currency**: `$`/USD, `€`/EUR, `rubl`/RUB, `tenge`/KZT, `so'm`/UZS.
   If no currency word is found (often lost as `???`), use the job country's currency (RU → RUB, KZ → KZT, else UZS),
   and fall back to UZS if that gives an implausible amount.
3. **Detect pay period**: `kunlik`/daily ×26, weekly ×4.33, hourly ×208, otherwise monthly.
4. **Extract numbers**: supports `3.000.000`, `3,000,000`, `3 000 000`, `2.5`, `3mln`, `3 milyon`, `400 ming`,
   and ranges like `2 - 8 mln` (multiplier applies to both ends).
5. **Plausibility filter**: keep amounts between 300,000 and 200,000,000 UZS/month. This removes ages (`18-35`), percentages and similar noise.
6. `salary_min_uzs` / `salary_max_uzs` = min/max of what's left. **`salary_uzs`** = their midpoint.

**Exchange rates**: official Central Bank of Uzbekistan rates (cbu.uz) dated **29.11.2024**,
in effect on 2024-12-01, the last date in the dataset:

| Currency | UZS per 1 unit |
|---|---|
| USD | 12,865.05 |
| EUR | 13,550.76 |
| RUB | 116.73 |
| KZT | 24.97 |

| Salary status | Rows | Meaning |
|---|---|---|
| `parsed` | 16,113 | amount extracted |
| `negotiable` | 2,506 | "Kelishiladi", "Negotiable", "Suhbat asosida"… |
| `missing` | 565 | empty / placeholder |
| `unparsed` | 3,432 | text without a usable amount (mostly lost Cyrillic) |

### Salary imputation
Rows without a parsed salary get the **average salary of their occupation** (primary occupation, computed
from parsed salaries). An occupation needs at least 3 known salaries for its average to be used. Otherwise,
and for jobs with no occupation, the **global average** (6,700,691 UZS) is used.

**6,503 salaries were filled in:**

| Original status | by occupation mean | by global mean | total |
|---|---|---|---|
| negotiable | 1,059 | 1,447 | 2,506 |
| missing (empty) | 213 | 352 | 565 |
| unparsed | 697 | 2,735 | 3,432 |
| **total** | **1,969** | **4,534** | **6,503** |

Every imputed row has `is_salary_imputed = TRUE` and `salary_imputation_method` set, so you can exclude
imputed values from analysis.

### Skills
* Each `requirement_skills.skill` cell is **split** on `,` and `;` into separate rows, but not inside
  brackets (`Office (Word, Excel)` stays together) and not inside numbers (`1,5 yil`).
  50,288 raw rows became 52,501 after the split.
* **Standardized**: matching uses a normalized key (case-insensitive, trimmed, no bullets or trailing punctuation),
  so `Python`, `python` and `PYTHON.` are one skill. The label shown is the most common original spelling.
  23,191 raw distinct values became 18,153 skills, 18,150 of them used by a vacancy.
* 12,096 fully corrupted (`????`) or empty fragments were dropped.

### Channels
* A vacancy is linked to the channel it was posted in: `jobs.message_id` → `messages.id` → `messages.chat_id` → `channels.chat_id`.
* **Platform**: `Telegram` if the chat ID has Telegram's channel/supergroup format (`-100…`), `Other` for any other ID,
  `Unknown` if there is no ID. In this dataset every identified channel is Telegram, so no row is `Other`.
* 21 channels are listed in `channels.csv`. 4 more appear only in `messages.csv` and are kept as `Unlisted channel <id>`.
* The `username` and `title` headers of `channels.csv` are swapped in the source (`title` holds the @handle). This is corrected.
* **2,758 vacancies have an `Unknown` channel.** They come from one import batch (2024-09-21) with broken message IDs:
  2,738 point to no message, and 20 hit an unrelated message by chance. The 20 are detected because the message
  is newer than the vacancy.
* `fact_jobs.requirements_count` counts all requirements stated in a vacancy, including ones whose Cyrillic text was lost.
  Use it, not `bridge_job_skills`, to compare how well channels describe their vacancies. Otherwise channels that
  post in Cyrillic look worse than they are.

### Locations
The source fields `country_code`, `country` and `city` often contradict each other. The rules come from reading
the conflicting posts:

| In the source | Meaning | Result |
|---|---|---|
| Russia + Toshkent (55 vacancies like this) | job abroad, posted by a recruiter in Uzbekistan | country kept, city → `Unknown` |
| Uzbekistan + Aktobe / "Rossiya" (20) | `UZ` is the source's default value | the stated foreign country is used |
| "Online" as country (108) | a way of working, not a place | real country if stated or implied by the city, else `Unknown`; `is_remote_work = TRUE` |
| no country + Toshkent | country is missing | Uzbekistan |
| `CH` + "Chet el" | "chet el" = abroad, not Switzerland | `International` |

* `Europe` and `International` mean "abroad, exact country not stated".
* City spellings are merged (`Tashkent` → `Toshkent`, `Krasnayar` → `Krasnoyarsk`), placeholders (`Hudud`, `Not provided`)
  become `Unknown`, and only the first city of a list is kept. 690 raw cities became 300.

#### Region
`dim_locations.region` is one of the 14 official regions of Uzbekistan, `Outside Uzbekistan` or `Unknown`.
`etl/regions.py` lists the cities, districts and markets of every region. The rules, in order:

1. **The city decides**: `Chirchiq` → `Toshkent viloyati`, `Chilonzor` → `Toshkent shahri`, `Qo'qon` → `Farg'ona viloyati`.
2. **"Toshkent" is checked against the address.** 837 posts say "Toshkent", but their address is in Tashkent Region
   (`Zangiota tumani`, `Nazarbek`, `Keles`). They get `Toshkent viloyati`, and `city` becomes `Unknown`.
3. **No usable city**: the address decides (`Unknown` + "Urganch tumani" → `Xorazm viloyati`).
4. **No evidence, or places in two different regions**: `Unknown`. The channel is not used as evidence, because
   channels named after one region also post jobs from others.

Tashkent landmarks named after other places do not count as those places: "Samarqand darvoza", "Beruniy metro",
"Farg'ona yo'li".

| Region | Vacancies | Region | Vacancies |
|---|---|---|---|
| Toshkent shahri | 12,086 | Qashqadaryo viloyati | 215 |
| Andijon viloyati | 2,346 | Navoiy viloyati | 185 |
| Toshkent viloyati | 1,218 | Jizzax viloyati | 126 |
| Farg'ona viloyati | 751 | Surxondaryo viloyati | 105 |
| Xorazm viloyati | 672 | Sirdaryo viloyati | 89 |
| Buxoro viloyati | 455 | Qoraqalpog'iston Respublikasi | 76 |
| Samarqand viloyati | 393 | *Outside Uzbekistan* | 1,330 |
| Namangan viloyati | 281 | *Unknown* | 2,288 |

**How accurate is it?** 7,846 posts with a known region also carry a `Hudud: #...` ("area") hashtag, which the rules do not use:

* Tashkent city and Region counted as one: 99.8% agree.
* All 14 regions separate: 94.1% agree. Most differences are rule 2: the hashtag says only `#Toshkent`, the address is more exact.
* **Weak spot:** 5,882 posts say "Toshkent" with no further detail and count as the city. Where the address does show it,
  about 13% of "Toshkent" posts are in the Region, so the city total is probably somewhat too high.

#### ⚠️ `city` is not always a city
`dim_locations.city` keeps the place as the post named it: a city (`Chirchiq`), a district (`Chilonzor`), a landmark
(`Chorsu`) or a combination (`Toshkent Qibray`). A bare region name (`Xorazm`) goes to `region`, and `city` is `Unknown`.

* **For totals and comparisons use `region`**, not `city`.
* Leave out `Unknown`, and `Outside Uzbekistan` when you compare Uzbek regions.

### Professional fields
The source has no category, so each vacancy gets one broad field from keyword rules (`etl/fields.py`).
Subfields are not split out: marketing, finance and HR are all `Business`.

* **Text used**, first one that gives an answer: primary occupation (12,152 vacancies), job title (2,584),
  all listed occupations (146), search keywords (800). It is stored in `fact_jobs.field_source`.
* **Role beats workplace**: "mebel sotuvchisi" (furniture seller) is Sales, not Manufacturing.
* `Other` = readable text, but no specific field ("ishchi", "operator"). `Unknown` = the text was lost.

| Field | Vacancies | Field | Vacancies |
|---|---|---|---|
| Sales & Customer Service | 5,839 | IT | 390 |
| Manufacturing & Production | 2,842 | Education | 299 |
| Business | 1,533 | Media & Design | 288 |
| Transport & Logistics | 1,362 | Healthcare | 240 |
| Hospitality & Food Service | 1,328 | Agriculture | 164 |
| Household & Personal Services | 728 | *Other* | 2,122 |
| Construction & Repair | 669 | *Unknown* | 4,812 |

**Why `field_id` is stored in `fact_jobs` and not in `dim_occupations`:** the occupation does not determine
the field. `Operator` vacancies fall into 13 fields, and 7,577 vacancies have an `Unknown` occupation, although
many of them have a readable title. Storing the field per occupation would lose these cases.

### Other rules
* `created_at` → `DATE` (`YYYY-MM-DD`) for all rows. 0 rows failed to parse.
* 233 posts with `is_job_vacancy = 0` are not vacancies and are excluded.
* `job_type` is mapped to a fixed set (Full-Time, Part-Time, Internship, Temporary, Freelance, Contract, Seasonal, Remote, On-Site, Other, Unknown).
* Occupations: 6,705 corrupted/empty rows dropped. Jobs with no usable occupation get the `Unknown` member.

## Idempotency

Re-running the pipeline never creates duplicates:
* Dimensions have a **UNIQUE natural key** and are loaded with `INSERT … ON CONFLICT DO UPDATE`.
* `fact_jobs` uses the source `jobs.id` as primary key and is upserted the same way.
* Bridge rows of the loaded jobs are deleted and re-inserted, so a changed skill list is reflected correctly.
* Locations, skills and occupations that no vacancy uses (for example after a rule change) are removed from the dimensions.
* The whole load runs in **one transaction**. If anything fails, nothing is written.

Verified by running the pipeline twice: all row counts were identical.

## Known limitations
* Lost Cyrillic text cannot be restored. Those salaries, skills and occupations are imputed or dropped.
* Occupations in different languages (`Kuryer` vs `Courier`) are not merged. That would need translation or fuzzy matching.
* Professional fields come from keyword rules, not from labelled data, so some vacancies are misclassified.
  A vacancy that lists several different jobs still gets only one field.
* `dim_locations.city` mixes cities, districts and landmarks. Use `region` for totals (see [Locations](#locations)).
* 5,882 posts say only "Toshkent" and give no district. They count as Tashkent city, but some may be in Tashkent Region.
* Salary ranges can be very wide (`1M – 15M`), and the midpoint is only an approximation.
* Jobs removed from a later source file are not deleted from the warehouse (rows are kept, not overwritten).

## Business analysis (Task 2)

All queries are in [`analysis.sql`](analysis.sql) and use the star schema above (`fact_jobs` + `dim_*` + bridge tables).

**Scope of the data.** 22,616 vacancies posted in Uzbek Telegram job channels between **2024-09-21 and 2024-12-01**.
Salaries are monthly amounts in UZS. Every salary analysis uses **only real (non-imputed) salaries**
(`NOT is_salary_imputed`, 16,113 vacancies), because imputed values are occupation or global averages, not real offers.

### 1. Most in-demand skills

**Question:** What are the top 5 most requested skills in the chosen sector?
**Sector:** `Sales & Customer Service`, the largest field (5,839 vacancies). Only vacancies in Uzbekistan.
**Tables:** `dim_skills` → `bridge_job_skills` → `fact_jobs` → `dim_locations`, `dim_fields`.

| Skill | Vacancies |
|---|---|
| Good communication skills | 286 |
| O'zbek tilida ravon so'zlashish *(fluent Uzbek)* | 257 |
| Ishga mas'uliyat bilan yondashish *(responsible attitude to work)* | 176 |
| Ichki tartib va qoidalarga rioya qilish *(following internal rules)* | 145 |
| Fluency in Uzbek language | 124 |

**Conclusion:** Sales employers ask for soft skills and language, not technical skills: communication, fluent Uzbek,
responsibility and discipline. "O'zbek tilida ravon so'zlashish" and "Fluency in Uzbek language" are the same requirement
in two languages. Together they appear in 381 vacancies, so **fluent Uzbek is the real #1 requirement**.

### 2. Regional salary disparities

#### A) Tashkent city vs the regions

**Question:** What is the percentage difference in average salaries between Tashkent city and the regions?
**Tables:** `fact_jobs` → `dim_locations`.

**Methodology**
* **Groups:** `region = 'Toshkent shahri'` (10,074 vacancies with a real salary) vs all other Uzbek regions, including
  `Toshkent viloyati` (3,764). `Unknown` and `Outside Uzbekistan` are excluded.
* **Average:** a weighted average over all vacancies of the group (every vacancy counts once).
* **Formula:** percentage difference of X relative to Y = `(X − Y) / Y × 100`. Y is the reference group.
  The same gap gives two numbers, depending on which group is the reference:

| Measure | Formula | Result |
|---|---|---|
| How much more Tashkent city pays | `(Tashkent − Regions) / Regions × 100` | **+25.25%** |
| How much less the regions pay | `(Regions − Tashkent) / Tashkent × 100` | **−20.16%** |

**Conclusion:** An average vacancy in Tashkent city offers **25.3% more** than one in the regions. Put the other way, the
regions pay 20.2% less than the capital. Both numbers describe the same gap.

#### B) Growth in the number of vacancies by region

**Question:** Which region shows the highest growth in the number of job vacancies?
**Tables:** `fact_jobs` → `dim_locations`. All vacancies are counted, including those with an imputed salary.

**Methodology**
* **Period: October 2024 vs November 2024.** These are the only full months. The data starts on 21 September
  (10 days) and ends on 1 December (1 day). Comparing a partial month with a full one would show fake growth or decline.
* **Formula:** `growth % = (Nov − Oct) / Oct × 100`, calculated with `LAG()` over months for each region.
* **Minimum base:** regions with fewer than 30 vacancies in October are excluded (a jump from 3 to 9 would show as +200%).
* **Market baseline:** all Uzbek vacancies with a known region fell from 7,495 to 6,597 (**−12.0%**).
  A region doing better than −12% grew relative to the market.

| Region | Oct 2024 | Nov 2024 | Growth % |
|---|---|---|---|
| Xorazm viloyati | 129 | 480 | +272.09 |
| Jizzax viloyati | 37 | 51 | +37.84 |
| Navoiy viloyati | 59 | 78 | +32.20 |
| Buxoro viloyati | 147 | 162 | +10.20 |
| Samarqand viloyati | 124 | 135 | +8.87 |
| Farg'ona viloyati | 283 | 308 | +8.83 |
| Surxondaryo viloyati | 44 | 45 | +2.27 |
| Qashqadaryo viloyati | 81 | 77 | −4.94 |
| Sirdaryo viloyati | 38 | 33 | −13.16 |
| Toshkent shahri | 4,741 | 3,951 | −16.66 |
| Andijon viloyati | 1,066 | 828 | −22.33 |
| Namangan viloyati | 125 | 82 | −34.40 |
| Toshkent viloyati | 607 | 333 | −45.14 |

**Conclusion:** Xorazm shows the highest growth (+272%), but this comes from **data collection, not hiring**.
Two Xorazm channels that are missing from `channels.csv` (`Unlisted channel -1001768465212` and `-1001482423188`) grew
from 64 posts in October to 429 in November. Without them, Xorazm went from 65 to 51 vacancies. The regions with real
growth are **Jizzax (+37.8%) and Navoiy (+32.2%)**, both on small bases. Tashkent city (−16.7%) and Tashkent region
(−45.1%) shrank faster than the market.

### 3. "Golden" professions

**Question:** Which occupations have the fewest vacancies but offer the highest salaries (a sign of talent shortage)?
**Tables:** `fact_jobs` → `dim_occupations` (primary occupation of each vacancy).

**Methodology**
* **Rare:** 3 to 10 vacancies. 1–2 vacancies are mostly unique job titles (typos, extra words), not rare professions.
* **Enough salary data:** at least 3 vacancies with a real salary.
* **High pay:** the occupation's **median** real salary is above the market median (4,500,000 UZS).
  The median is used instead of the average or maximum, so that one extreme post can't decide the result.
* The `Unknown` occupation is excluded. 171 occupations pass all conditions.
* Several occupations have exactly the same median (e.g. three at 55,191,064). Ties are sorted by name, so the output is the same on every run. Four occupations share 10th place (33,449,130); only the first by name is shown.

| Occupation | Vacancies | Median salary, UZS | What is behind the number |
|---|---|---|---|
| Savdo Agent | 5 | 143,000,000 | ⚠️ parsing error: "5,500,000 so'm + **kunlik** bonuslar" (daily bonuses) was read as a daily rate × 26. Same ad by one company, reposted 4 times |
| Visa Operator | 4 | 66,898,260 | ⚠️ "$5200 gacha" (up to $5,200). One company, same ad 4 times |
| Advertising | 9 | 55,191,064 | ⚠️ "$30–$300 daily" ads, looks like spam |
| Reklama sotuv menejer | 6 | 55,191,064 | ⚠️ same type: "Kunlik 30$ dan 300$" ($30–$300 a day), reposted |
| Reklama sotuv menejeri | 4 | 55,191,064 | ⚠️ same "$30–$300 a day" ad |
| Yuvuvchi | 4 | 51,546,562.5 | ⚠️ "Kunlik 2500–3000 rubl \| Oylik 60–85k rubl": a monthly amount multiplied as daily |
| Qurilish | 3 | 47,600,685 | ⚠️ "2.700 – 4700 $", probably a mistyped amount |
| Ishchi qiz | 5 | 46,280,000 | ⚠️ "3.5 mln + **kunlik** 60,000" (daily meal money) read as a daily rate. One employer, 4 reposts |
| Payvandchi | 7 | 38,595,150 | welders, mostly USD offers for work abroad ($2,000–$4,000) |
| Advertising Manager | 7 | 33,449,130 | ⚠️ "$100 per day" and "$30 - $300 per day" advertising ads, same spam-like type |

**Conclusion:** The top of this ranking is **not a talent shortage but data artifacts**: salary-period parsing errors,
one employer reposting the same ad several times, and spam-like advertising offers. Real specialist roles appear lower
in the list, for example Java Developer (median 19.3M UZS, rank 16), Flutter Developer (15.4M, rank 19) and
Project Manager (12.6M, rank 28). These are the more believable candidates for "golden" professions.

### 4. Channel quality

**Question:** Through which channels are the highest-quality vacancies posted?
**Tables:** `fact_jobs` → `dim_channels`.

**Definition of a high-quality vacancy (both conditions):**
1. **High salary:** a real (non-imputed) salary in the **top 25%** of all real salaries, i.e. ≥ 75th percentile
   (7,500,000 UZS).
2. **Clearly defined requirements:** at least **3 stated requirements** (`requirements_count ≥ 3`). This column also
   counts requirements whose Cyrillic text was lost, so channels posting in Russian are not penalized.

**Metric:** the **share** of a channel's salaried vacancies that are high-quality (`high_quality_pct`), not the raw count.
Otherwise the biggest channel wins automatically. Only channels with at least 30 salaried vacancies are compared.
The `Unknown` channel is excluded.

| Channel | Handle | Salaried vacancies | Median salary, UZS | Avg requirements | High-quality % |
|---|---|---|---|---|---|
| UzDev Jobs - IT Jobs | uzdev_jobs | 71 | 12,865,050 | 7.93 | **76.1** |
| Unlisted channel -1001880345849 | — | 44 | 12,750,000 | 1.64 | 36.4 |
| ISHGA TAKLIF ELON | Ishga_marhamat_elonlari | 174 | 5,000,000 | 2.63 | 21.8 |
| Jobmarket.uz \| digital jobs | jobmarket_uz | 88 | 6,500,000 | 2.67 | 21.6 |
| ISH KEREMI | ish_keremi | 947 | 6,250,000 | 2.72 | 20.1 |
| ISH QIDIRING \| ISHLAR | ish_qidiring | 455 | 5,500,000 | 2.35 | 17.8 |
| Ishtopar.uz | ishtoparkanal | 914 | 5,000,000 | 2.42 | 15.6 |
| Uzworks.uz - Jobs In Tashkent | rabota_vakansiya_toshkent_ishlar | 434 | 4,500,000 | 2.25 | 15.2 |
| TOSHKENT ISH BOR | toshkent_ish_kerak_elon | 36 | 7,000,000 | 2.36 | 13.9 |
| ISHTOP.UZ | ishtopuz_rasmiy | 1,031 | 4,750,000 | 2.96 | 13.8 |
| ISHBOR | Toshkent_ishchi_kerak_bor_ishbor | 606 | 4,250,000 | 2.20 | 12.5 |
| ISHBOR | vakansiya_bor_kerak_toshkent | 6,844 | 4,500,000 | 2.28 | 12.2 |
| ISH BOR | TOSHKENTDA_ISHTOP_ISH_QIDIRISH | 798 | 4,500,000 | 2.10 | 11.7 |
| FARGONA ISH BOR | Fargona_ish_bor_ishlar | 301 | 4,000,000 | 2.48 | 11.6 |
| ISH BORMI | Sevgi_va_dostlik_tanishuvlar_oz | 338 | 4,500,000 | 1.88 | 8.9 |
| ISH BOR ANDIJONDA | ish_bor_andijo | 566 | 3,275,000 | 2.11 | 8.7 |
| Unlisted channel -1001482423188 | — | 57 | 2,500,000 | 2.54 | 7.0 |
| VAKANSIYA ISH BOR | vakansiya_ish_bor_tez | 68 | 5,500,000 | 2.54 | 4.4 |
| Unlisted channel -1001768465212 | — | 256 | 3,120,000 | 2.05 | 1.6 |

**Conclusion:** The specialized IT channel **UzDev Jobs** posts by far the highest-quality vacancies: 76% meet both
conditions, with about 8 requirements per post. The big general channels post the most vacancies but only 9–20% are
high-quality. For example, ISHBOR has 6,844 salaried vacancies but a high-quality share of only 12.2%.
**Volume and quality don't go together.**

### 5. Additional analysis: do remote jobs pay more than on-site jobs?

**Question:** Do remote vacancies in Uzbekistan offer higher salaries than on-site ones?
**Tables:** `fact_jobs` → `dim_locations`. Same method and formula as 2A, groups split by `is_remote_work`.

| Measure | Formula | Result |
|---|---|---|
| How much more remote jobs pay | `(Remote − On-site) / On-site × 100` | **+59.19%** |
| How much less on-site jobs pay | `(On-site − Remote) / Remote × 100` | **−37.18%** |

**Verification (not part of the query output):** only **57** remote vacancies have a real salary, vs 13,781 on-site ones.
21 of the 57 are paid in USD. The **medians** are 5,000,000 UZS (remote) vs 4,500,000 UZS (on-site), only **+11%**.

**Conclusion:** By average, remote jobs pay 59% more, but this rests on a small group pulled up by a few USD-paid jobs.
The typical (median) remote job pays only about 11% more than an on-site one, so the remote premium is real but small.

### Limitations: why these results are approximate

The numbers describe **the job-posting market as captured in this dataset**, not the whole labor market of Uzbekistan.
On top of the pipeline limitations in [Known limitations](#known-limitations):

**Source and coverage**
* **Only Telegram channels, only about 10 weeks** (21 Sep – 1 Dec 2024). Job sites, company websites, word of mouth and
  seasonal effects are not represented. Only two full months exist, so any trend is based on a single month-to-month change.
* **Channel coverage changes over time.** New channels entering the data look like market growth (see Xorazm in 2B).
  2,758 vacancies from the first import batch (21 Sep) have no channel at all.
* **A post is not a hire.** The data shows what employers advertise, not how many people they hire or actually pay.
* **"Outside Uzbekistan" means jobs offered to Uzbeks abroad** (mostly Russia), posted in Uzbek channels.
  It says nothing about those countries' own job markets.

**Duplicates**
* **The same ad is often reposted**, in several channels or several times in one channel (e.g. one company in Q3
  appears 4 times). The warehouse keeps each post as a separate vacancy. A rough check: about 7,300 vacancies have the
  same job title and salary text as an earlier post. Not all of them are reposts, but many are, so counts are inflated,
  especially for active advertisers.

**Salaries**
* **28.8% of vacancies have no usable salary** ("negotiable", missing, or lost Cyrillic). They are left out of salary
  analyses. Higher-paid jobs often say "negotiable", so real salaries may be somewhat underestimated.
* **Free-text parsing makes mistakes.** The most common one: the word *kunlik* ("daily") anywhere in the text marks the
  salary as daily and multiplies it by 26, even when it refers to "daily bonuses" or daily meal money. This turns a
  5.5M monthly salary into 143M. 344 real salaries are 30M UZS or higher, and some of them are errors like this.
* **Salary ranges are reduced to their midpoint.** "1M – 15M" becomes 8M, which may be far from the real offer.
* **One exchange rate** (CBU, 29.11.2024) is used for the whole period, for USD, EUR, RUB and KZT.
* **Averages are sensitive to outliers.** 2A and 5 use averages, so a few extreme or wrongly parsed salaries can move
  them. Medians (used in 3 and 4) are more robust.

**Text and classification**
* **Lost Cyrillic text:** many Russian-language posts lost their skills, occupations and salaries, so they are
  underrepresented in every analysis.
* **Synonyms and languages are not merged:** "O'zbek tilida ravon so'zlashish" / "Fluency in Uzbek language",
  "Reklama" / "Advertising", "Ko'chmas mulk agenti" / "Real Estate Agent". Real demand per skill or occupation is
  split across several names, so single entries look rarer than they are.
* **Fields come from keyword rules**, and only the primary occupation is used, so some vacancies are in the wrong field.
* **Region "Toshkent shahri" is probably somewhat too large:** 5,882 posts say only "Toshkent", and about 13% of
  such posts with a detailed address turn out to be in Tashkent region.

**Analyst choices**
* The thresholds are choices, not facts: the minimum base of 30 (2B), the band of 3–10 vacancies with at least 3 real
  salaries (3), the top 25% salary and at least 3 requirements (4), and at least 30 salaried vacancies per channel (4).
  Different thresholds would change the exact rankings.

**What the results are still good for.** The same rules are applied to every group, so **comparisons inside the
dataset are fair**, even where the absolute numbers are off. The main findings are large enough to survive these errors:
Tashkent pays about a quarter more than the regions; specialized channels post much better vacancies than mass channels;
sales jobs screen mainly for soft skills and Uzbek fluency; and the vacancy count fell in most regions from October to
November. Where a result is caused by the data rather than the market (Xorazm growth, the top of the "golden"
professions list), this is stated next to the result.
