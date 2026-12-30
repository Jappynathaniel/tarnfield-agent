"""Turn what documents say into comparable values. Returns None when it cannot be sure."""
from __future__ import annotations

import re
from datetime import date, datetime

CONSTRUCTION = ["fire_resistive", "masonry_noncombustible", "noncombustible", "joisted_masonry", "frame"]
LEGAL_WORDS = {"llc", "inc", "co", "ltd", "corp", "company", "group", "the", "incorporated", "limited"}


def money(text: str) -> float | None:
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(k|m|b|million|thousand|billion)?\b", str(text).lower())
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    return n * {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}.get(m.group(2), 1)


def boolean(text: str) -> bool | None:
    t = str(text).strip().lower()
    if t in {"true", "yes", "y", "sprinklered"}:
        return True
    if t in {"false", "no", "n", "none", "unsprinklered"}:
        return False
    return None


def construction(text: str) -> str | None:
    t = re.sub(r"[^a-z]+", "_", str(text).lower()).strip("_").replace("non_combustible", "noncombustible")
    return next((c for c in CONSTRUCTION if t == c or t.startswith(c)), None)


def day(text: str) -> str | None:
    t = str(text).strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%B %d, %Y", "%d %B %Y"):  # US order assumed for slashes
        try:
            return datetime.strptime(t, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def year(text: str) -> int | None:
    m = re.search(r"\b(18|19|20)\d{2}\b", str(text))
    return int(m.group(0)) if m and date.today().year >= int(m.group(0)) else None


def name_key(text: str) -> str:
    words = re.sub(r"[^a-z0-9 ]+", " ", str(text).lower()).split()
    return " ".join(w for w in words if w not in LEGAL_WORDS)


def squash(text: str) -> str:
    return " ".join(str(text).split()).lower()
