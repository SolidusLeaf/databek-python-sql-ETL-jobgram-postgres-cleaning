"""Extract: read raw CSVs as plain strings (no type guessing, cleaning happens later)."""
import logging

import pandas as pd

from . import config

log = logging.getLogger(__name__)


def extract_all() -> dict[str, pd.DataFrame]:
    frames = {}
    for name, filename in config.SOURCE_FILES.items():
        path = config.DATA_DIR / filename
        # dtype=str + keep_default_na=False: keep "NULL"/"N/A" as text so we decide how to treat them.
        frames[name] = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig",
                                   usecols=config.SOURCE_COLUMNS.get(name))
        log.info("Extracted %-12s %7d rows from %s", name, len(frames[name]), filename)
    return frames
