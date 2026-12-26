"""Transform: clean raw frames and shape them into star-schema tables.

Output tables use *natural keys* (e.g. skill_key "python"); the loader swaps
them for database surrogate IDs. Every cleaning decision is counted in `report`.
"""
import logging
import re

import pandas as pd

from . import config, fields, regions
from .salary import parse_salary
from .text_utils import PLACEHOLDERS, clean_text, fix_text, normalize_key

log = logging.getLogger(__name__)
UNKNOWN = "Unknown"
UNKNOWN_KEY = "unknown"

# --------------------------------------------------------------------------- helpers

def title_words(text: str) -> str:
    """'farg'ona viloyati' -> "Farg'ona Viloyati" (str.title() would give "Farg'Ona")."""
    return re.sub(r"(^|[ -])(\w)", lambda m: m.group(1) + m.group(2).upper(), text)


def pick_display_names(keys: pd.Series, names: pd.Series) -> pd.DataFrame:
    """For each normalized key keep the most frequent original spelling as its label.

    e.g. key "python" seen as {"Python": 40, "python": 7, "PYTHON": 2} -> "Python".
    Ties are broken alphabetically so reruns give identical output.
    """
    counts = pd.DataFrame({"key": keys, "name": names}).value_counts().reset_index(name="n")
    best = counts.sort_values(["key", "n", "name"], ascending=[True, False, True])
    best = best.drop_duplicates("key")[["key", "name"]]
    best["name"] = best["name"].map(lambda s: s[:1].upper() + s[1:])
    return best.reset_index(drop=True)


# --------------------------------------------------------------------------- locations

CODE_TO_COUNTRY = {
    "UZ": "Uzbekistan", "RU": "Russia", "KZ": "Kazakhstan", "KG": "Kyrgyzstan", "TJ": "Tajikistan",
    "US": "United States", "TR": "Turkey", "DE": "Germany", "GB": "United Kingdom",
    "KR": "South Korea", "NO": "Norway", "HR": "Croatia", "CH": "Switzerland", "BG": "Bulgaria",
    "DK": "Denmark", "SK": "Slovakia", "RS": "Serbia", "AE": "United Arab Emirates", "CN": "China",
    "AM": "Armenia", "LV": "Latvia", "LT": "Lithuania", "JP": "Japan", "NZ": "New Zealand",
    "EU": "Europe", "INT": "International",      # abroad, exact country not stated
}
CODE_ALIASES = {
    "USA": "US", "UK": "GB", "KOR": "KR", "#RU": "RU", "#ROSSIYA": "RU", "QOZOQISTON": "KZ", "+998": "UZ",
    "CHET EL": "INT", "VARIOUS": "INT", "EU, AU": "INT", "EU, NA": "INT",
}
# Country names as they appear in the data (Uzbek and English) -> code.
COUNTRY_NAMES = [(code, re.compile(pattern)) for code, pattern in [
    ("UZ", r"o'?zbek|uzbek|^o'z$"), ("RU", r"ros+iya|russia"), ("KZ", r"qozo[qg]|kazakh"), ("KG", r"qirg'?iz|kyrgyz"),
    ("TJ", r"tojik|tajik"), ("US", r"amerika|united states"), ("TR", r"turk(?:ey|iy?a)"), ("DE", r"german"),
    ("GB", r"angliya|britaniya|qirollik|united kingdom"), ("KR", r"kore"), ("NO", r"norv|norway"), ("HR", r"xorvat|croat"),
    ("CH", r"shveyts|switz"), ("BG", r"b[ou]lgar"), ("DK", r"dani|danmark|denmark"), ("SK", r"slovak"), ("RS", r"serb"),
    ("AE", r"amirlik|emirates|dubay"), ("CN", r"xitoy|china"), ("AM", r"armen"), ("LV", r"latvi"), ("LT", r"litva|lithuan"),
    ("JP", r"yaponiya|japan"), ("NZ", r"zeland|zealand"), ("EU", r"yevropa|europe"), ("INT", r"chet el|international|xalqaro"),
]]
ONLINE = re.compile(r"\bon-?la?[iy]+n|^onl?$")       # a way of working, not a place -> is_remote_work

UZBEK_PLACES = re.compile(
    r"^(?:toshkent|andijon|samarqand|buxoro|urganch|namangan|farg'ona|navoiy|jizzax|qashqadaryo|qarshi|xorazm|termiz"
    r"|surxondaryo|sirdaryo|guliston|nukus|qoraqalpog'iston|xiva|qo'qon|marg'ilon|chirchiq|angren|olmaliq|chilonzor|zangiota)\b")
FOREIGN_CITIES = {  # only cities that occur with a wrong "Uzbekistan" in the data
    "aktobe": "KZ", "almati": "KZ", "astana": "KZ", "krasnoyarsk": "RU", "sankt-peterburg": "RU", "abu-dabi": "AE",
}
CITY_PLACEHOLDERS = re.compile(
    r"^(?:hudud|not provided|unspecified|undisclosed|not specified|multiple|various|all cities|hammasi|specify if|belirtilmemi"
    r"|shahar nomi|shahar markazi|viloyat(?: tuman.*)?|raysentr|shaxar raddom|raddom|bu erda|ozon sklad)")
CITY_ALIASES = {alias: city for city, aliases in {
    "toshkent": "tashkent, toshket, toshken, toskent, to'skent, to'shkent, tashkent t, toshkent t",
    "toshkent viloyati": "toshkent vil, toshkent viloyat, tashkent region, tashkent viloyati",
    "farg'ona": "fargona, fergana, far'ona, fargon", "urganch": "urgench, urgach", "andijon": "andijan, anijon",
    "samarqand": "samarkand", "buxoro": "bukhara", "navoiy": "navoi", "jizzax": "jizzakh", "qarshi": "karshi, karshe",
    "termiz": "termez", "xorazm": "horazm, xorazim, xorazm viloyati", "xiva": "khiva", "qo'qon": "qoqon, kokand",
    "marg'ilon": "margilon, margilan, magilon", "chirchiq": "chirchik", "yangiyo'l": "yangiyol, yangiyul",
    "guliston": "gulistoni", "surxondaryo": "surxandaryo", "ohangaron": "oxangaron", "shahrixon": "shaxrixon",
    "qoraqalpog'iston": "qoraqalpogiston", "qo'shko'pir": "koshkopir", "chilonzor": "chilonzor tumani, chilanzar, chilonozr",
    "moskva": "moscow, maskva", "aktobe": "aktober", "astana": "oston",
    "moskva viloyati": "moskva oblast, moskva vilojati, podmoskovye, podmoskoviye, podmoskva, podmaskva",
    "krasnoyarsk": "krasnyar, krasnayar, krasnyarsk, krasanayar, krasnayarsk, krasnayarskiy, kerasnayrs, krasnaiarskiy, "
                   "krasnoyarskiy, krasnoyarskiy kray",
    "sankt-peterburg": "sankt peterburg, saint petersburg", "khabarovsk": "habarovsk", "podolsk": "podol'sk",
    "yekaterinburg": "ekaterinburg", "novokuznetsk": "novokuznetskiy",
    "amur oblasti": "amur, amurskiy, amur oblast, amur region",
}.items() for alias in aliases.split(", ")}


def country_from_name(text: str):
    """Country code named in a text; 'INT' when several countries are listed."""
    key = normalize_key(text)
    found = [code for code, rx in COUNTRY_NAMES if rx.search(key)]
    return None if not found else found[0] if len(found) == 1 else "INT"


def clean_city(city_raw: str):
    """Normalized city key, or None for placeholders, lost text and 'online'."""
    text = re.sub(r"\?{2,}", " ", fix_text(city_raw))        # "?????? (urganch)" -> "(urganch)"
    if not clean_text(text):
        return None
    key = re.sub(r"^(?:offline|near)\s+", "", normalize_key(text))
    key = re.split(r"[,;/|&]|\s+(?:va|and|or)\b", key)[0]     # "Namangan, Toshkent" -> first city only
    key = (re.sub(r"\(.*", "", key) or key).strip(" ()")    # drop notes: "troitsk (moskva)"
    key = re.sub(r"\s+(shahri|shahar|shaxar|sh|city)$", "", key)  # "Toshkent shahri" -> "toshkent"
    key = CITY_ALIASES.get(key, key)
    return None if not key or CITY_PLACEHOLDERS.search(key) or ONLINE.search(key) else key


def resolve_location(code_raw: str, name_raw: str, city_raw: str) -> tuple:
    """Return (iso_code, country, city), resolving contradictions between the three inputs.

    Findings from reading the conflicting posts:
    * "UZ" is the source's default, so any foreign country named next to it is the real one.
    * A foreign country with an Uzbek city is a job abroad; the city is the recruiter's office.
    """
    code = fix_text(code_raw).upper()
    code = CODE_ALIASES.get(code, code)
    code = code if code in CODE_TO_COUNTRY else None
    city = clean_city(city_raw)
    city_country = country_from_name(city) if city else None   # a country typed as the city
    if city_country:
        city = None
    # Most specific evidence first; "UZ" only counts when nothing foreign is stated.
    evidence = [country_from_name(name_raw), city_country, FOREIGN_CITIES.get(city), code]
    country = next((c for c in evidence if c and c != "UZ"), None)
    is_uzbek_city = bool(city and UZBEK_PLACES.search(city))
    if country is None and ("UZ" in evidence or is_uzbek_city):
        country = "UZ"
    if country != "UZ" and is_uzbek_city:
        city = None
    if country == "UZ" and city == "osh":       # here "osh" is the dish (plov), not the Kyrgyz city
        city = None
    iso = country if country not in (None, "INT") else None
    return iso, CODE_TO_COUNTRY.get(country, UNKNOWN), title_words(city) if city else UNKNOWN


def clean_locations(loc: pd.DataFrame, report: dict) -> pd.DataFrame:
    df = pd.DataFrame({"job_id": loc["job_id"].astype(int)})
    resolved = [resolve_location(*r) for r in zip(loc["country_code"], loc["country"], loc["city"])]
    df[["country_code", "country", "city"]] = pd.DataFrame(resolved, index=df.index, dtype=object)
    df["full_address"] = loc["full_address"].map(clean_text)
    split = [regions.split_region_city(city, addr) if country == "Uzbekistan"
             else (UNKNOWN if country == UNKNOWN else regions.ABROAD, city)
             for country, city, addr in zip(df["country"], df["city"], df["full_address"])]
    df[["region", "city"]] = pd.DataFrame(split, index=df.index, dtype=object)
    online = pd.concat([loc[c].map(lambda v: bool(ONLINE.search(normalize_key(v))))
                        for c in ("country_code", "country", "city")], axis=1).any(axis=1)
    df["is_remote_work"] = (loc["is_remote_work"] == "1") | online
    df["raw_country_code"] = loc["country_code"].str.upper().str.strip()  # salary currency hint
    report["locations"] = {"rows_marked_online": int(online.sum())}
    return df.drop_duplicates("job_id")


# --------------------------------------------------------------------------- occupations

def clean_occupations(occ: pd.DataFrame, report: dict) -> tuple:
    """-> (dim frame [key,name], bridge [job_id,key], primary [job_id,key])."""
    df = occ.assign(job_id=occ["job_id"].astype(int), src_id=occ["id"].astype(int))
    df["name"] = df["occupation"].map(clean_text)
    report["occupations"] = {"raw_rows": len(df), "dropped_corrupted_or_empty": int(df["name"].isna().sum())}
    df = df.dropna(subset=["name"])
    df["key"] = df["name"].map(normalize_key)
    df = df[df["key"] != ""].sort_values("src_id")

    dim = pick_display_names(df["key"], df["name"])
    bridge = df.drop_duplicates(["job_id", "key"])[["job_id", "key"]]
    primary = bridge.drop_duplicates("job_id")  # first listed occupation = primary
    dim = pd.concat([dim, pd.DataFrame([{"key": UNKNOWN_KEY, "name": UNKNOWN}])]).drop_duplicates("key")
    report["occupations"].update(distinct_raw=int(occ["occupation"].nunique()), distinct_clean=len(dim))
    return dim, bridge, primary


# --------------------------------------------------------------------------- skills

def split_skills(text: str) -> list:
    """Split a skills cell on ',' and ';' — but not inside brackets, and not in '1,5'.

    "Python, SQL; Office (Word, Excel)" -> ["Python", "SQL", "Office (Word, Excel)"]
    A tiny char scanner is used because a regex cannot track bracket depth.
    """
    parts, buf, depth = [], [], 0
    for i, ch in enumerate(text):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        in_number = ch == "," and 0 < i < len(text) - 1 and text[i - 1].isdigit() and text[i + 1].isdigit()
        if ch in ",;" and depth == 0 and not in_number:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]


def clean_skills(skills: pd.DataFrame, report: dict) -> tuple:
    """-> (dim [key,name], bridge [job_id,key], stated requirements per job)."""
    df = skills.assign(job_id=skills["job_id"].astype(int))
    df["part"] = df["skill"].map(fix_text).map(split_skills)
    df = df.explode("part").dropna(subset=["part"])          # 1 cell -> N rows (normalization)
    rows_after_split = len(df)
    # Count stated requirements *before* dropping unreadable ones: lost Cyrillic text
    # is an export fault and must not make a vacancy look vaguely described.
    stated = df[~df["part"].str.casefold().isin(PLACEHOLDERS)].groupby("job_id").size()
    df["name"] = df["part"].map(clean_text)
    df = df.dropna(subset=["name"])
    df["key"] = df["name"].map(normalize_key)
    df = df[df["key"].str.contains(r"\w", regex=True)]
    bridge = df.drop_duplicates(["job_id", "key"])[["job_id", "key"]]
    dim = pick_display_names(df["key"], df["name"])
    report["skills"] = {
        "raw_rows": len(skills),
        "rows_after_split": rows_after_split,
        "dropped_corrupted_or_empty": rows_after_split - len(df),
        "duplicate_job_skill_pairs_removed": len(df) - len(bridge),
        "distinct_raw": int(skills["skill"].nunique()),
        "distinct_clean": len(dim),
        "job_skill_links": len(bridge),
    }
    return dim, bridge, stated


# --------------------------------------------------------------------------- channels

TELEGRAM_CHAT_ID = re.compile(r"^-100\d+$")  # Telegram's ID format for channels/supergroups


def detect_platform(chat_id: str) -> str:
    """'Telegram' by ID format, 'Unknown' when there is no ID, 'Other' for anything else."""
    if not clean_text(chat_id):
        return UNKNOWN
    return "Telegram" if TELEGRAM_CHAT_ID.match(chat_id.strip()) else "Other"


def clean_channel_name(raw: str):
    """Drop lost characters and dangling separators: 'UzAutoJobs | ??? (??)' -> 'UzAutoJobs'."""
    text = re.sub(r"\?+", " ", fix_text(raw))
    text = re.sub(r"\(\s*\)", " ", text)
    return re.sub(r"\s+", " ", text).strip(" |-") or None


def clean_channels(channels: pd.DataFrame, messages: pd.DataFrame, report: dict) -> pd.DataFrame:
    """One row per channel: listed in channels.csv, only seen in messages.csv, or 'Unknown'."""
    listed = pd.DataFrame({
        "channel_key": channels["chat_id"].str.strip(),
        # The source headers are swapped: "username" holds the display name, "title" the @handle.
        "channel_name": channels["username"].map(clean_channel_name),
        "channel_handle": channels["title"].map(clean_text),
        "member_count": pd.to_numeric(channels["member_count"], errors="coerce").astype("Int64"),
    }).drop_duplicates("channel_key")
    listed["channel_name"] = listed["channel_name"].fillna(listed["channel_handle"])

    seen = messages["chat_id"].str.strip()
    unlisted = sorted(set(seen[seen.map(clean_text).notna()]) - set(listed["channel_key"]))
    extra = pd.DataFrame([{"channel_key": k, "channel_name": f"Unlisted channel {k}"} for k in unlisted]
                         + [{"channel_key": UNKNOWN_KEY, "channel_name": UNKNOWN}])
    dim = pd.concat([listed, extra], ignore_index=True)
    dim["platform"] = dim["channel_key"].map(lambda k: UNKNOWN if k == UNKNOWN_KEY else detect_platform(k))
    report["channels"] = {"listed": len(listed), "unlisted_seen_in_messages": len(unlisted)}
    return dim


def link_channels(jobs: pd.DataFrame, messages: pd.DataFrame, report: dict) -> pd.Series:
    """channel_key per job, via jobs.message_id -> messages.id -> messages.chat_id.

    One import batch has broken message_ids; a few hit an unrelated message by chance.
    They are caught by time: a vacancy cannot be created before the message it came from.
    """
    msg = messages.drop_duplicates("id").set_index("id")
    key = jobs["message_id"].map(msg["chat_id"].str.strip())
    posted = pd.to_datetime(jobs["message_id"].map(msg["created_at"]), errors="coerce", format="mixed")
    created = pd.to_datetime(jobs["created_at"], errors="coerce", format="mixed")
    impossible = key.notna() & (created < posted)
    report["channels"]["jobs_message_not_found"] = int(key.isna().sum())
    report["channels"]["jobs_false_link_rejected"] = int(impossible.sum())
    usable = key.notna() & ~impossible & key.map(clean_text).notna()
    return key.where(usable, UNKNOWN_KEY)


# --------------------------------------------------------------------------- professional fields

def classify_fields(jobs: pd.DataFrame, occ_bridge: pd.DataFrame, primary_occ: pd.DataFrame,
                    keywords: pd.DataFrame, report: dict) -> pd.DataFrame:
    """-> [field_name, field_source] per job, taken from the most reliable text that gives an answer.

    Order: primary occupation, job title, all listed occupations, search keywords.
    `jobs` needs a job_id index; the last two sources are majority votes over several texts.
    """
    kw = keywords.assign(job_id=keywords["job_id"].astype(int), text=keywords["keyword"].map(clean_text))
    title = jobs["job_name"].map(clean_text)
    occupation = primary_occ.set_index("job_id")["key"].reindex(jobs.index)
    candidates = {
        "occupation": occupation.map(fields.classify),
        "job_name": title.map(fields.classify),
        "all_occupations": occ_bridge.groupby("job_id")["key"].agg(fields.classify_many),
        "keywords": kw.dropna(subset=["text"]).groupby("job_id")["text"].agg(fields.classify_many),
    }
    out = pd.DataFrame({"field_name": None, "field_source": None}, index=jobs.index, dtype=object)
    for source, found in candidates.items():
        found = found.reindex(jobs.index)
        use = out["field_name"].isna() & found.notna()
        out.loc[use, "field_name"] = found[use]
        out.loc[use, "field_source"] = source
    # No match: "Other" if we could read a title/occupation, "Unknown" if the text was lost.
    readable = title.notna() | occupation.notna()
    out["field_name"] = out["field_name"].fillna(readable.map({True: fields.OTHER, False: fields.UNKNOWN}))
    report["fields"] = {"jobs_per_field": out["field_name"].value_counts().to_dict(),
                        "classified_by_source": out["field_source"].value_counts().to_dict()}
    return out


# --------------------------------------------------------------------------- jobs (fact)

JOB_TYPE_RULES = [  # first rule whose keyword is in the text wins
    ("Full-Time", ("full", "to'liq", "to'la")), ("Part-Time", ("part",)),
    ("Internship", ("intern", "amaliyot")), ("Temporary", ("temp",)), ("Freelance", ("freelance",)),
    ("Contract", ("contract",)), ("Seasonal", ("season",)),
    ("Remote", ("remote", "online", "onlayn")), ("On-Site", ("on-site", "offline", "offlayn")),
]


def normalize_job_type(raw: str) -> str:
    text = clean_text(raw)
    if not text:
        return UNKNOWN
    key = text.casefold()
    return next((label for label, kws in JOB_TYPE_RULES if any(k in key for k in kws)), "Other")


def normalize_language(raw: str):
    key = (clean_text(raw) or "").casefold()
    key = {"uzbek": "uz", "russian": "ru", "english": "en"}.get(key, key)
    return key if key in {"uz", "ru", "en", "kz"} else None


def impute_salaries(fact: pd.DataFrame, report: dict) -> pd.DataFrame:
    """Fill missing salary_uzs with the mean of the job's occupation.

    Occupation means need >= MIN_SALARIES_FOR_OCCUPATION_MEAN known salaries to be
    trusted; otherwise (or for 'Unknown' occupation) the global mean is used.
    """
    known = fact[fact["salary_status"] == "parsed"]
    stats = known[known["occupation_key"] != UNKNOWN_KEY].groupby("occupation_key")["salary_uzs"].agg(["mean", "count"])
    occ_mean = stats.loc[stats["count"] >= config.MIN_SALARIES_FOR_OCCUPATION_MEAN, "mean"]
    global_mean = known["salary_uzs"].mean()

    missing = fact["salary_uzs"].isna()
    by_occ = fact["occupation_key"].map(occ_mean)
    use_occ = missing & by_occ.notna()
    use_global = missing & ~use_occ
    fact.loc[use_occ, "salary_uzs"] = by_occ[use_occ]
    fact.loc[use_global, "salary_uzs"] = global_mean
    fact["is_salary_imputed"] = missing
    fact["salary_imputation_method"] = None
    fact.loc[use_occ, "salary_imputation_method"] = "occupation_mean"
    fact.loc[use_global, "salary_imputation_method"] = "global_mean"
    fact["salary_uzs"] = fact["salary_uzs"].round(0)

    imputed = fact[missing]
    report["salary"]["imputed_total"] = int(missing.sum())
    report["salary"]["imputed_by_status_and_method"] = {
        f"{s}/{m}": int(n) for (s, m), n in imputed.groupby(["salary_status", "salary_imputation_method"]).size().items()
    }
    report["salary"]["global_mean_uzs"] = round(float(global_mean))
    report["salary"]["occupations_with_usable_mean"] = int(len(occ_mean))
    return fact


def build_fact(jobs: pd.DataFrame, locations: pd.DataFrame, primary_occ: pd.DataFrame,
               messages: pd.DataFrame, stated_requirements: pd.Series, report: dict) -> pd.DataFrame:
    df = jobs[jobs["is_job_vacancy"] == "1"].copy()           # drop posts that are not vacancies
    report["jobs"] = {"raw_rows": len(jobs), "dropped_not_vacancy": len(jobs) - len(df)}
    df["job_id"] = df["id"].astype(int)
    df = df.drop_duplicates("job_id")
    df["channel_key"] = link_channels(df, messages, report)   # needs the full timestamp
    df["requirements_count"] = df["job_id"].map(stated_requirements).fillna(0).astype(int)

    # created_at -> DATE (YYYY-MM-DD); format="mixed" tolerates any input format.
    created = pd.to_datetime(df["created_at"], errors="coerce", format="mixed")
    report["jobs"]["invalid_created_at"] = int(created.isna().sum())
    df["created_at"] = created.dt.strftime("%Y-%m-%d")

    df = df.merge(locations, on="job_id", how="left")
    df["country"] = df["country"].fillna(UNKNOWN)
    df["region"] = df["region"].fillna(UNKNOWN)
    df["city"] = df["city"].fillna(UNKNOWN)
    df["is_remote_work"] = df["is_remote_work"].fillna(False).astype(bool)

    df = df.merge(primary_occ.rename(columns={"key": "occupation_key"}), on="job_id", how="left")
    df["occupation_key"] = df["occupation_key"].fillna(UNKNOWN_KEY)
    report["jobs"]["without_occupation"] = int((df["occupation_key"] == UNKNOWN_KEY).sum())

    # Salary: parse free text -> monthly UZS range; midpoint is the single salary value.
    parsed = [parse_salary(s, c) for s, c in zip(df["job_salary"], df["raw_country_code"].fillna(""))]
    df["salary_status"] = [p.status for p in parsed]
    df["salary_currency_original"] = [p.currency for p in parsed]
    df["salary_period"] = [p.period for p in parsed]
    df["salary_min_uzs"] = [p.min_uzs for p in parsed]
    df["salary_max_uzs"] = [p.max_uzs for p in parsed]
    df["salary_uzs"] = (df["salary_min_uzs"] + df["salary_max_uzs"]) / 2
    report["salary"] = {
        "status_counts": df["salary_status"].value_counts().to_dict(),
        "original_currency_counts": df["salary_currency_original"].value_counts().to_dict(),
        "period_counts": df["salary_period"].value_counts().to_dict(),
    }
    df = impute_salaries(df, report)

    df["job_name"] = df["job_name"].map(clean_text)
    df["company_name"] = df["company_name"].map(clean_text)
    df["job_type"] = df["job_type"].map(normalize_job_type)
    df["input_language"] = df["input_language"].map(normalize_language)
    df["is_active"] = df["is_active"] == "1"
    df["message_id"] = pd.to_numeric(df["message_id"], errors="coerce").astype("Int64")
    df["salary_raw"] = df["job_salary"].map(lambda s: fix_text(s) or None)
    report["jobs"]["loaded_rows"] = len(df)

    return df[[
        "job_id", "message_id", "job_name", "company_name", "job_type", "input_language",
        "country", "region", "city", "occupation_key", "channel_key", "requirements_count", "salary_raw", "salary_status",
        "salary_currency_original", "salary_period", "salary_min_uzs", "salary_max_uzs",
        "salary_uzs", "is_salary_imputed", "salary_imputation_method",
        "full_address", "is_remote_work", "is_active", "created_at",
    ]]


# --------------------------------------------------------------------------- entry point

def transform_all(raw: dict) -> tuple:
    """Raw frames -> (dict of star-schema frames, quality report)."""
    report = {}
    locations = clean_locations(raw["locations"], report)
    occ_dim, occ_bridge, occ_primary = clean_occupations(raw["occupations"], report)
    skill_dim, skill_bridge, stated_requirements = clean_skills(raw["skills"], report)
    channel_dim = clean_channels(raw["channels"], raw["messages"], report)
    fact = build_fact(raw["jobs"], locations, occ_primary, raw["messages"], stated_requirements, report)
    job_fields = classify_fields(fact.set_index("job_id"), occ_bridge, occ_primary, raw["keywords"], report)
    fact = fact.join(job_fields, on="job_id")

    # Keep only links to jobs that made it into the fact table.
    job_ids = set(fact["job_id"])
    skill_bridge = skill_bridge[skill_bridge["job_id"].isin(job_ids)]
    occ_bridge = occ_bridge[occ_bridge["job_id"].isin(job_ids)]
    report["skills"]["job_skill_links"] = len(skill_bridge)

    dim_locations = (fact[["country", "region", "city"]].drop_duplicates()
                     .merge(locations.drop_duplicates("country")[["country", "country_code"]], on="country", how="left"))
    report["locations"].update({"distinct_locations": len(dim_locations),
                                "vacancies_per_uzbek_region":
                                    fact.loc[fact["country"] == "Uzbekistan", "region"].value_counts().to_dict(),
                           "distinct_raw_city": int(raw["locations"]["city"].nunique()),
                           "distinct_clean_city": int(dim_locations["city"].nunique())})
    tables = {
        "dim_locations": dim_locations,
        "dim_occupations": occ_dim.rename(columns={"key": "occupation_key", "name": "occupation_name"}),
        "dim_channels": channel_dim,
        "dim_fields": pd.DataFrame({"field_name": fields.ALL_FIELDS}),
        "dim_skills": skill_dim.rename(columns={"key": "skill_key", "name": "skill_name"}),
        "fact_jobs": fact,
        "bridge_job_skills": skill_bridge.rename(columns={"key": "skill_key"}),
        "bridge_job_occupations": occ_bridge.rename(columns={"key": "occupation_key"}),
    }
    for name, df in tables.items():
        log.info("Transformed %-24s %7d rows", name, len(df))
    return tables, report
