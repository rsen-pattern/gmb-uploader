"""
Phone number parsing, formatting, and validation utilities.

Wraps the ``phonenumbers`` library to provide E.164 formatting, type detection,
and country inference geared towards GBP bulk upload workflows.
"""

from __future__ import annotations

import logging

import phonenumbers
from phonenumbers import (
    NumberParseException,
    PhoneNumberType,
    geocoder,
    is_valid_number,
    number_type,
    format_number,
    PhoneNumberFormat,
    parse as pn_parse,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Country prefix mapping
# ---------------------------------------------------------------------------

COUNTRY_PHONE_PREFIXES: dict[str, str] = {
    "AU": "+61",
    "US": "+1",
    "CA": "+1",
    "GB": "+44",
    "NZ": "+64",
    "IE": "+353",
    "IN": "+91",
    "SG": "+65",
    "HK": "+852",
    "MY": "+60",
    "PH": "+63",
    "DE": "+49",
    "FR": "+33",
    "IT": "+39",
    "ES": "+34",
    "NL": "+31",
    "JP": "+81",
    "KR": "+82",
    "BR": "+55",
    "MX": "+52",
    "ZA": "+27",
    "AE": "+971",
}

# Reverse lookup: prefix -> country code (first match wins for shared prefixes)
_PREFIX_TO_COUNTRY: dict[str, str] = {}
for _cc, _prefix in COUNTRY_PHONE_PREFIXES.items():
    _PREFIX_TO_COUNTRY.setdefault(_prefix, _cc)


# ---------------------------------------------------------------------------
# Phone-number type label mapping
# ---------------------------------------------------------------------------

_TYPE_LABELS: dict[PhoneNumberType, str] = {
    PhoneNumberType.MOBILE: "mobile",
    PhoneNumberType.FIXED_LINE: "landline",
    PhoneNumberType.FIXED_LINE_OR_MOBILE: "mobile",  # treat ambiguous as mobile
    PhoneNumberType.TOLL_FREE: "toll_free",
    PhoneNumberType.PREMIUM_RATE: "premium_rate",
    PhoneNumberType.SHARED_COST: "shared_cost",
    PhoneNumberType.VOIP: "voip",
    PhoneNumberType.PERSONAL_NUMBER: "personal",
    PhoneNumberType.PAGER: "pager",
    PhoneNumberType.UAN: "uan",
    PhoneNumberType.VOICEMAIL: "voicemail",
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_phone(raw_phone: str, country_code: str = "AU") -> str:
    """Parse a raw phone string and format it to E.164.

    Leading/trailing whitespace and common decorative characters (dashes,
    parentheses, dots, spaces) are tolerated.

    Args:
        raw_phone: The phone number as entered by the user.
        country_code: ISO 3166-1 alpha-2 default country code used when the
            number lacks an international prefix.  Defaults to ``"AU"``.

    Returns:
        The phone number in E.164 format (e.g. ``"+61412345678"``).

    Raises:
        ValueError: If the input cannot be parsed into a valid phone number.
    """
    if not raw_phone or not raw_phone.strip():
        raise ValueError("Phone number is empty.")

    cleaned = raw_phone.strip()

    try:
        parsed = pn_parse(cleaned, country_code.upper())
    except NumberParseException as exc:
        raise ValueError(
            f"Cannot parse phone number '{raw_phone}': {exc}"
        ) from exc

    if not is_valid_number(parsed):
        raise ValueError(
            f"Phone number '{raw_phone}' is not a valid number "
            f"for region {country_code}."
        )

    return format_number(parsed, PhoneNumberFormat.E164)


def validate_phone(phone_e164: str) -> dict:
    """Validate an E.164-formatted phone number.

    Args:
        phone_e164: A phone number string expected to be in E.164 format
            (e.g. ``"+61412345678"``).

    Returns:
        A dict with the following keys:

        - ``valid`` (bool): Whether the number is valid.
        - ``type`` (str): One of ``"mobile"``, ``"landline"``, ``"toll_free"``,
          ``"voip"``, or ``"unknown"``.
        - ``country`` (str): ISO 3166-1 alpha-2 country code, or ``"unknown"``.
        - ``e164`` (str): The number in E.164 format (echoed back for
          convenience).
        - ``error`` (str | None): Error message if ``valid`` is ``False``.
    """
    result: dict = {
        "valid": False,
        "type": "unknown",
        "country": "unknown",
        "e164": phone_e164,
        "error": None,
    }

    if not phone_e164 or not phone_e164.strip():
        result["error"] = "Phone number is empty."
        return result

    try:
        parsed = pn_parse(phone_e164, None)
    except NumberParseException as exc:
        result["error"] = str(exc)
        return result

    result["valid"] = is_valid_number(parsed)

    # Type detection
    nt = number_type(parsed)
    result["type"] = _TYPE_LABELS.get(nt, "unknown")

    # Country detection
    region = phonenumbers.region_code_for_number(parsed)
    result["country"] = region if region else "unknown"

    if not result["valid"]:
        result["error"] = f"Number is not valid for region {result['country']}."

    return result


def infer_country_from_phone(phone: str) -> str:
    """Try to determine the country from a phone number string.

    Attempts to parse the number without a default region and extract the
    region code.  Falls back to prefix-based lookup.

    Args:
        phone: A phone number, ideally with an international prefix.

    Returns:
        An ISO 3166-1 alpha-2 country code (e.g. ``"AU"``), or ``"unknown"``
        if detection fails.
    """
    if not phone or not phone.strip():
        return "unknown"

    cleaned = phone.strip()

    # Try parsing without a default region (works when +prefix is present)
    try:
        parsed = pn_parse(cleaned, None)
        region = phonenumbers.region_code_for_number(parsed)
        if region:
            return region
    except NumberParseException:
        pass

    # Fallback: match against known prefixes (longest prefix first)
    if cleaned.startswith("+"):
        sorted_prefixes = sorted(_PREFIX_TO_COUNTRY.keys(), key=len, reverse=True)
        for prefix in sorted_prefixes:
            if cleaned.startswith(prefix):
                return _PREFIX_TO_COUNTRY[prefix]

    return "unknown"
