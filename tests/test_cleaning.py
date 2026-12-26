"""Unit tests for the tricky cleaning rules (run: python -m pytest)."""
import pandas as pd
import pytest

from etl.config import EXCHANGE_RATES_TO_UZS as RATES
from etl.fields import ALL_FIELDS, classify, classify_many
from etl.regions import PLACES, find_region, split_region_city
from etl.salary import parse_salary
from etl.text_utils import clean_text, fix_text, normalize_key
from etl.transform import (classify_fields, clean_channel_name, clean_channels, clean_locations, detect_platform,
                           link_channels, resolve_location, split_skills)


@pytest.mark.parametrize("raw, country, expected", [
    ("3.000.000 so'm", "UZ", (3_000_000, 3_000_000)),
    ("2,500,000 - 4,000,000 soÆm", "UZ", (2_500_000, 4_000_000)),        # mojibake apostrophe
    ("3 000 000-7 500 000", "UZ", (3_000_000, 7_500_000)),
    ("2 - 8 mln so'm", "UZ", (2_000_000, 8_000_000)),                    # multiplier shared by range
    ("3 milyondan 10 milyongacha", "UZ", (3_000_000, 10_000_000)),
    ("11.000.000 mln", "UZ", (11_000_000, 11_000_000)),                  # no double multiplication
    ("4000.000 - 6000.000 UZS", "UZ", (4_000_000, 6_000_000)),
    ("$500-$1000", "UZ", (500 * RATES["USD"], 1000 * RATES["USD"])),
    ("80 000 rubldan 150 000 rublgacha", "UZ", (80_000 * RATES["RUB"], 150_000 * RATES["RUB"])),
    ("65.000 ??????? 100.000", "RU", (65_000 * RATES["RUB"], 100_000 * RATES["RUB"])),  # currency from country
    ("10 000 000 ù 13 000 000", "RU", (10_000_000, 13_000_000)),         # RUB implausible -> UZS
    ("Yosh 18-35, 3.000.000", "UZ", (3_000_000, 3_000_000)),             # ages filtered out
])
def test_salary_parsed(raw, country, expected):
    result = parse_salary(raw, country)
    assert result.status == "parsed"
    assert (result.min_uzs, result.max_uzs) == pytest.approx(expected)


def test_daily_salary_is_converted_to_monthly():
    result = parse_salary("Kunlik 150.000 so'm", "UZ")
    assert result.period == "day" and result.min_uzs == 150_000 * 26


@pytest.mark.parametrize("raw, status", [
    ("Kelishiladi", "negotiable"), ("Negotiable", "negotiable"), ("Suhbat asosida", "negotiable"),
    ("", "missing"), ("NULL", "missing"), ("Not specified", "missing"),
    ("???? ???????? ????????", "unparsed"),
])
def test_salary_without_amount(raw, status):
    assert parse_salary(raw, "UZ").status == status


def test_split_skills_respects_brackets_and_decimals():
    assert split_skills("Python, SQL; Office (Word, Excel)") == ["Python", "SQL", "Office (Word, Excel)"]
    assert split_skills("1,5 yil tajriba") == ["1,5 yil tajriba"]


def test_skill_keys_are_case_and_punctuation_insensitive():
    assert normalize_key("Python") == normalize_key(" python. ") == normalize_key("PYTHON")
    assert normalize_key("1C") == "1c"


def test_text_repair_and_corruption():
    assert fix_text("O?zbekiston") == "O'zbekiston"
    assert fix_text("O&#39;zbekiston") == "O'zbekiston"
    assert clean_text("?????? ???????") is None
    assert clean_text("N/A") is None


@pytest.mark.parametrize("code, name, city, expected", [
    ("uz", "Oæzbekiston", "Tashkent", ("UZ", "Uzbekistan", "Toshkent")),
    ("UZ", "Uzbekistan", "Toshkent shahri", ("UZ", "Uzbekistan", "Toshkent")),
    ("UZ", "Uzbekistan", "Far?ona", ("UZ", "Uzbekistan", "Farg'ona")),
    ("UZ", "Uzbekistan", "Namangan, Toshkent", ("UZ", "Uzbekistan", "Namangan")),
    ("UZ", "Uzbekistan", "Hudud", ("UZ", "Uzbekistan", "Unknown")),           # placeholder ("region")
    ("", "Rossiya", "Krasnayar", ("RU", "Russia", "Krasnoyarsk")),
    ("KG", "??????????", "Osh", ("KG", "Kyrgyzstan", "Osh")),
    # job abroad posted by a recruiter in Uzbekistan: keep the country, drop the city
    ("RU", "Rossiya", "Toshkent", ("RU", "Russia", "Unknown")),
    ("KR", "South Korea", "Andijon", ("KR", "South Korea", "Unknown")),
    # "UZ" is the source default: a stated foreign place is more specific
    ("UZ", "Qozoqiston", "Aktobe", ("KZ", "Kazakhstan", "Aktobe")),
    ("UZ", "Uzbekistan", "Rossiya", ("RU", "Russia", "Unknown")),
    ("UZ", "Uzbekistan", "Sankt-Peterburg", ("RU", "Russia", "Sankt-Peterburg")),
    # "Online" is not a country
    ("Online", "O'zbekiston", "Toshkent", ("UZ", "Uzbekistan", "Toshkent")),
    ("ONLINE", "Onlayn", "Toshkent", ("UZ", "Uzbekistan", "Toshkent")),
    ("Online", "Online", "", (None, "Unknown", "Unknown")),
    ("CH", "Chet el", "", (None, "International", "Unknown")),                # "chet el" = abroad
    ("N/A", "N/A", "NULL", (None, "Unknown", "Unknown")),
])
def test_resolve_location(code, name, city, expected):
    assert resolve_location(code, name, city) == expected


def test_online_becomes_a_remote_flag():
    loc = pd.DataFrame({"job_id": ["1", "2", "3"], "country_code": ["Online", "UZ", "UZ"],
                        "country": ["Onlayn", "Uzbekistan", "Uzbekistan"], "city": ["Toshkent", "Online", "Toshkent"],
                        "full_address": [""] * 3, "is_remote_work": ["0", "0", "0"]})
    assert clean_locations(loc, {})["is_remote_work"].tolist() == [True, True, False]


def test_channel_platform_and_name():
    assert detect_platform("-1001721874224") == "Telegram"
    assert detect_platform("hh.uz") == "Other"
    assert detect_platform("") == detect_platform("NULL") == "Unknown"
    assert clean_channel_name("UzAutoJobs | ??? ?? ???????? (??????)") == "UzAutoJobs"
    assert clean_channel_name("???? ???") is None


def test_channel_linking_rejects_missing_and_impossible_messages():
    messages = pd.DataFrame({"id": ["1", "2", "3"], "chat_id": ["-1001", "-1001", ""],
                             "created_at": ["2024-10-01 10:00:00", "2024-11-01 10:00:00", "2024-10-01 10:00:00"]})
    jobs = pd.DataFrame({"message_id": ["1", "2", "3", "99"], "created_at": ["2024-10-01 15:00:00"] * 4})
    report = {"channels": {}}
    # valid link | message newer than job | message without a chat | message not in export
    assert link_channels(jobs, messages, report).tolist() == ["-1001", "unknown", "unknown", "unknown"]
    assert report["channels"] == {"jobs_message_not_found": 1, "jobs_false_link_rejected": 1}


def test_unlisted_channels_and_unknown_member_are_kept():
    channels = pd.DataFrame({"chat_id": ["-1001"], "username": ["ISHBOR"], "title": ["ishbor_uz"], "member_count": ["5"]})
    messages = pd.DataFrame({"chat_id": ["-1001", "-1002", ""]})
    dim = clean_channels(channels, messages, {}).set_index("channel_key")
    assert dim["platform"].to_dict() == {"-1001": "Telegram", "-1002": "Telegram", "unknown": "Unknown"}


@pytest.mark.parametrize("text, field", [
    ("Backend Developer", "IT"), ("Network Administrator", "IT"), ("Business Developer", "Business"),
    ("SMM manager", "Business"), ("Buxgalter", "Business"),          # marketing/finance are not separate fields
    ("Mebel sotuvchisi", "Sales & Customer Service"),                # role beats workplace
    ("Mebel ustasi", "Manufacturing & Production"),
    ("Python mentor", "Education"), ("Farmatsevt", "Healthcare"), ("Chicken farm worker", "Agriculture"),
    ("Avto-kuryer", "Transport & Logistics"), ("Ofitsiant", "Hospitality & Food Service"),
    ("Afitsant", "Hospitality & Food Service"), ("Textile worker", "Manufacturing & Production"),
    ("Operator", None), ("Ishchi", None), ("Shvetsariyaga ish", None), (None, None), (float("nan"), None),
])
def test_field_of_a_title(text, field):
    assert classify(text) == field
    assert field is None or field in ALL_FIELDS


def test_field_majority_vote():
    assert classify_many(["Operator", "Call center", "Sotuv", "Buxgalter"]) == "Sales & Customer Service"
    assert classify_many(["Sotuvchi", "Buxgalter"]) is None          # tie: no guess
    assert classify_many(["Toshkent"]) is None


def test_field_fallback_order():
    jobs = pd.DataFrame({"job_name": ["Oshpaz", "Tikuvchi", "Operator", "Ishchi", None]},
                        index=pd.Index([1, 2, 3, 4, 5], name="job_id"))
    primary = pd.DataFrame({"job_id": [1, 3], "key": ["sotuvchi", "operator"]})
    keywords = pd.DataFrame({"job_id": ["3", "4"], "keyword": ["Call center", "Toshkent"]})
    out = classify_fields(jobs, primary, primary, keywords, {})
    assert out["field_name"].tolist() == ["Sales & Customer Service", "Manufacturing & Production",
                                          "Sales & Customer Service", "Other", "Unknown"]
    assert out["field_source"].tolist() == ["occupation", "job_name", "keywords", None, None]


@pytest.mark.parametrize("text, region", [
    ("Toshkent", "Toshkent shahri"), ("Chilonzor 19", "Toshkent shahri"), ("Mirzo Ulug'bek tumani", "Toshkent shahri"),
    ("Toshkent viloyati", "Toshkent viloyati"), ("Toshkent tumani", "Toshkent viloyati"), ("Chirchiq", "Toshkent viloyati"),
    ("Yuqori Chirchiq", "Toshkent viloyati"), ("Zangota", "Toshkent viloyati"), ("Toshkent, Nazarbek", "Toshkent viloyati"),
    ("Farg'ona", "Farg'ona viloyati"), ("Fargona Qo'qon", "Farg'ona viloyati"), ("Urgench", "Xorazm viloyati"),
    # places in Tashkent that are named after other regions
    ("Beruniy metro", "Toshkent shahri"), ("Toshkent, Farg'ona yo'li 22", "Toshkent shahri"),
    ("Samarqand darvoza", "Toshkent shahri"), ("Bozor qarshisida", None), ("Keles, Beruniy metrosidan avtobus", "Toshkent viloyati"), ("Parkentskiy bozori", "Toshkent shahri"), ("Parkent tumani", "Toshkent viloyati"),
    # not decidable
    ("Toshkent va Toshkent viloyati", None), ("Yashnobod, Chirchiq", None), ("Buxoro Navoi", None), ("Vodiy", None), ("", None), (None, None),
])
def test_find_region(text, region):
    assert find_region(text) == region


@pytest.mark.parametrize("city, address, expected", [
    ("Toshkent", None, ("Toshkent shahri", "Toshkent")),
    ("Toshkent", "Zangiota tumani, Nazarbek", ("Toshkent viloyati", "Unknown")),    # address corrects a vague city
    ("Toshkent", "Nukus ko'chasi 44", ("Toshkent shahri", "Toshkent")),
    ("Chirchiq", "Chilonzor", ("Toshkent viloyati", "Chirchiq")),                   # a precise city is kept
    ("Xorazm", None, ("Xorazm viloyati", "Unknown")),                               # region, not a city
    ("Unknown", "Urganch shahri", ("Xorazm viloyati", "Unknown")),
    ("Unknown", "Bozor yonida", ("Unknown", "Unknown")),
])
def test_split_region_city(city, address, expected):
    assert split_region_city(city, address) == expected


def test_all_14_regions_are_mapped():
    assert len(PLACES) == 14


def test_region_outside_uzbekistan():
    loc = pd.DataFrame({"job_id": ["1", "2"], "country_code": ["RU", ""], "country": ["Rossiya", ""], "city": ["Moskva", ""],
                        "full_address": ["", ""], "is_remote_work": ["0", "0"]})
    assert clean_locations(loc, {})["region"].tolist() == ["Outside Uzbekistan", "Unknown"]
