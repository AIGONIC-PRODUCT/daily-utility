import re


E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
INDIA_LOCAL_RE = re.compile(r"^[6-9]\d{9}$")
INDIA_COUNTRY_PREFIX_RE = re.compile(r"^91[6-9]\d{9}$")
INDIA_E164_RE = re.compile(r"^\+91[6-9]\d{9}$")


def normalize_mobile_number(value: str) -> str:
    """Normalize a mobile number to strict E.164 format.

    Indian mobile representations supported:
    - 9999999991    -> +919999999991
    - 919999999991  -> +919999999991
    - +919999999991 -> +919999999991

    Numbers carrying other country codes (e.g. +19999999991) retain their exact
    prefix and are never matched against Indian numbers by the last 10 digits.
    """
    cleaned = re.sub(r"[\s().-]", "", (value or "").strip())
    if not cleaned:
        raise ValueError("Enter a valid international mobile number in E.164 format (e.g. +919876543210)")
    if INDIA_LOCAL_RE.fullmatch(cleaned):
        return f"+91{cleaned}"
    if INDIA_COUNTRY_PREFIX_RE.fullmatch(cleaned):
        return f"+{cleaned}"
    if not E164_RE.fullmatch(cleaned):
        raise ValueError("Enter a valid international mobile number in E.164 format (e.g. +919876543210)")
    if cleaned.startswith("+91") and not INDIA_E164_RE.fullmatch(cleaned):
        raise ValueError("Enter a valid 10-digit Indian mobile number starting with 6, 7, 8, or 9")
    return cleaned
