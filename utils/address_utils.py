"""
Address parsing, normalisation, and validation utilities for GBP uploads.

Provides regex-based address splitting for AU, US, UK, and NZ formats,
Google Address Validation API integration, and state/province normalisation.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import requests

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# State / province normalisation tables
# ---------------------------------------------------------------------------

AU_STATES: dict[str, str] = {
    # Full names -> abbreviations
    "new south wales": "NSW",
    "victoria": "VIC",
    "queensland": "QLD",
    "south australia": "SA",
    "western australia": "WA",
    "tasmania": "TAS",
    "northern territory": "NT",
    "australian capital territory": "ACT",
    # Already-abbreviated (pass through)
    "nsw": "NSW",
    "vic": "VIC",
    "qld": "QLD",
    "sa": "SA",
    "wa": "WA",
    "tas": "TAS",
    "nt": "NT",
    "act": "ACT",
}

US_STATES: dict[str, str] = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE",
    "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
    "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT",
    "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "district of columbia": "DC",
    # Pass-through for abbreviations
    "al": "AL", "ak": "AK", "az": "AZ", "ar": "AR", "ca": "CA", "co": "CO",
    "ct": "CT", "de": "DE", "fl": "FL", "ga": "GA", "hi": "HI", "id": "ID",
    "il": "IL", "in": "IN", "ia": "IA", "ks": "KS", "ky": "KY", "la": "LA",
    "me": "ME", "md": "MD", "ma": "MA", "mi": "MI", "mn": "MN", "ms": "MS",
    "mo": "MO", "mt": "MT", "ne": "NE", "nv": "NV", "nh": "NH", "nj": "NJ",
    "nm": "NM", "ny": "NY", "nc": "NC", "nd": "ND", "oh": "OH", "ok": "OK",
    "or": "OR", "pa": "PA", "ri": "RI", "sc": "SC", "sd": "SD", "tn": "TN",
    "tx": "TX", "ut": "UT", "vt": "VT", "va": "VA", "wv": "WV",
    "wi": "WI", "wy": "WY", "dc": "DC",
    # Note: "wa" maps to WA (Washington state). Context-dependent with AU.
}

CA_PROVINCES: dict[str, str] = {
    "alberta": "AB", "british columbia": "BC", "manitoba": "MB",
    "new brunswick": "NB", "newfoundland and labrador": "NL",
    "northwest territories": "NT", "nova scotia": "NS", "nunavut": "NU",
    "ontario": "ON", "prince edward island": "PE", "quebec": "QC",
    "saskatchewan": "SK", "yukon": "YT",
    # Pass-through
    "ab": "AB", "bc": "BC", "mb": "MB", "nb": "NB", "nl": "NL",
    "ns": "NS", "nu": "NU", "on": "ON", "pe": "PE", "qc": "QC",
    "sk": "SK", "yt": "YT",
}


# ---------------------------------------------------------------------------
# State normalisation
# ---------------------------------------------------------------------------

def normalize_state(state: str, country_code: str = "AU") -> str:
    """Normalise a state or province name to its standard abbreviation.

    Args:
        state: The state/province as typed by the user (e.g. ``"New South Wales"``).
        country_code: ISO 3166-1 alpha-2 country code.  Supported:
            ``"AU"``, ``"US"``, ``"CA"``.

    Returns:
        The canonical abbreviation (e.g. ``"NSW"``), or the original input
        stripped of whitespace if no match is found.
    """
    lookup_key = state.strip().lower()
    tables = {
        "AU": AU_STATES,
        "US": US_STATES,
        "CA": CA_PROVINCES,
    }
    table = tables.get(country_code.upper())
    if table is None:
        return state.strip()
    return table.get(lookup_key, state.strip())


# ---------------------------------------------------------------------------
# Address splitting (regex-based)
# ---------------------------------------------------------------------------

# Australia:  "Unit 1, 123 Main St, Sydney NSW 2000" or "123 Main St, Sydney, NSW 2000, Australia"
_RE_AU = re.compile(
    r"^(?P<line1>.+?),\s*"
    r"(?:(?P<line2>.+?),\s*)?"
    r"(?P<city>[A-Za-z\s]+?)\s+"
    r"(?P<state>NSW|VIC|QLD|SA|WA|TAS|NT|ACT)\s+"
    r"(?P<postal_code>\d{4})"
    r"(?:\s*,?\s*(?:Australia|AU))?$",
    re.IGNORECASE,
)

# USA:  "123 Main St, Springfield, IL 62704" or "123 Main St, Springfield, IL 62704, USA"
_RE_US = re.compile(
    r"^(?P<line1>.+?),\s*"
    r"(?:(?P<line2>.+?),\s*)?"
    r"(?P<city>[A-Za-z\s.]+?),\s*"
    r"(?P<state>[A-Z]{2})\s+"
    r"(?P<postal_code>\d{5}(?:-\d{4})?)"
    r"(?:\s*,?\s*(?:United States|USA|US))?$",
    re.IGNORECASE,
)

# UK:  "10 Downing Street, London, SW1A 2AA" or "10 Downing Street, London, SW1A 2AA, UK"
_RE_UK = re.compile(
    r"^(?P<line1>.+?),\s*"
    r"(?:(?P<line2>.+?),\s*)?"
    r"(?P<city>[A-Za-z\s]+?),?\s+"
    r"(?P<postal_code>[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})"
    r"(?:\s*,?\s*(?:United Kingdom|UK|GB))?$",
    re.IGNORECASE,
)

# New Zealand:  "123 Queen St, Auckland 1010" or "123 Queen St, Auckland 1010, New Zealand"
_RE_NZ = re.compile(
    r"^(?P<line1>.+?),\s*"
    r"(?:(?P<line2>.+?),\s*)?"
    r"(?P<city>[A-Za-z\s]+?)\s+"
    r"(?P<postal_code>\d{4})"
    r"(?:\s*,?\s*(?:New Zealand|NZ))?$",
    re.IGNORECASE,
)

_FORMAT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("AU", _RE_AU),
    ("US", _RE_US),
    ("GB", _RE_UK),
    ("NZ", _RE_NZ),
]


def split_address(full_address: str) -> dict[str, str]:
    """Split a single-line address string into structured components.

    Tries regex patterns for AU, US, UK, and NZ address formats in order.
    The first matching pattern wins.

    Args:
        full_address: A complete address on one line (e.g.
            ``"123 Main St, Sydney NSW 2000"``).

    Returns:
        A dict with keys: ``line1``, ``line2``, ``city``, ``state``,
        ``postal_code``, ``country_code``.  Values that could not be
        determined are set to ``""``.

    Notes:
        This is a best-effort heuristic. For authoritative results use
        :func:`validate_address_with_google`.
    """
    result: dict[str, str] = {
        "line1": "",
        "line2": "",
        "city": "",
        "state": "",
        "postal_code": "",
        "country_code": "",
    }

    if not full_address or not full_address.strip():
        return result

    address = full_address.strip()

    for country_code, pattern in _FORMAT_PATTERNS:
        match = pattern.match(address)
        if match:
            groups = match.groupdict()
            result["line1"] = (groups.get("line1") or "").strip()
            result["line2"] = (groups.get("line2") or "").strip()
            result["city"] = (groups.get("city") or "").strip()
            result["state"] = (groups.get("state") or "").strip()
            result["postal_code"] = (groups.get("postal_code") or "").strip()
            result["country_code"] = country_code

            # Normalise state for countries we support
            if result["state"] and country_code in ("AU", "US", "CA"):
                result["state"] = normalize_state(result["state"], country_code)

            # Normalise UK postal code spacing
            if country_code == "GB" and result["postal_code"]:
                pc = result["postal_code"].replace(" ", "").upper()
                result["postal_code"] = f"{pc[:-3]} {pc[-3:]}"

            logger.debug("Matched %s pattern for address: %s", country_code, address)
            return result

    # Fallback: put everything in line1
    logger.debug("No pattern matched for address: %s", address)
    result["line1"] = address
    return result


# ---------------------------------------------------------------------------
# Google Address Validation API
# ---------------------------------------------------------------------------

_GOOGLE_ADDRESS_VALIDATION_URL = (
    "https://addressvalidation.googleapis.com/v1:validateAddress"
)


def validate_address_with_google(
    address_dict: dict[str, str],
    api_key: str,
) -> dict[str, Any]:
    """Call the Google Address Validation API to verify an address.

    Args:
        address_dict: A structured address with keys ``line1``, ``line2``,
            ``city``, ``state``, ``postal_code``, ``country_code``.
        api_key: A valid Google Cloud API key with Address Validation enabled.

    Returns:
        A dict containing:

        - ``valid`` (bool): Whether Google considers the address deliverable.
        - ``formatted_address`` (str): The canonically formatted address.
        - ``components`` (dict): Parsed address components from the API.
        - ``verdict`` (dict): The full verdict object from the API.
        - ``error`` (str | None): Error message if the API call failed.
    """
    result: dict[str, Any] = {
        "valid": False,
        "formatted_address": "",
        "components": {},
        "verdict": {},
        "error": None,
    }

    # Build address lines
    address_lines = [address_dict.get("line1", "")]
    if address_dict.get("line2"):
        address_lines.append(address_dict["line2"])

    payload: dict[str, Any] = {
        "address": {
            "regionCode": address_dict.get("country_code", ""),
            "postalCode": address_dict.get("postal_code", ""),
            "administrativeArea": address_dict.get("state", ""),
            "locality": address_dict.get("city", ""),
            "addressLines": address_lines,
        }
    }

    try:
        response = requests.post(
            _GOOGLE_ADDRESS_VALIDATION_URL,
            json=payload,
            params={"key": api_key},
            timeout=10,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.error("Google Address Validation API call failed: %s", exc)
        result["error"] = f"API request failed: {exc}"
        return result

    data = response.json()
    api_result = data.get("result", {})

    verdict = api_result.get("verdict", {})
    result["verdict"] = verdict

    # Check deliverability
    granularity = verdict.get("validationGranularity", "")
    result["valid"] = granularity in (
        "PREMISE",
        "SUB_PREMISE",
        "PREMISE_PROXIMITY",
    )

    # Extract formatted address
    address_obj = api_result.get("address", {})
    result["formatted_address"] = address_obj.get("formattedAddress", "")

    # Extract components
    components: dict[str, str] = {}
    for component in address_obj.get("addressComponents", []):
        comp_type = component.get("componentType", "")
        comp_text = component.get("componentName", {}).get("text", "")
        if comp_type and comp_text:
            components[comp_type] = comp_text
    result["components"] = components

    return result


# ---------------------------------------------------------------------------
# Address formatting
# ---------------------------------------------------------------------------

def format_address(address_dict: dict[str, str]) -> str:
    """Format a structured address dict back into a single-line string.

    Constructs the string based on ``country_code`` conventions.  Falls back
    to a comma-separated concatenation of non-empty values.

    Args:
        address_dict: A dict with keys ``line1``, ``line2``, ``city``,
            ``state``, ``postal_code``, ``country_code``.

    Returns:
        A human-readable single-line address string.
    """
    line1 = address_dict.get("line1", "").strip()
    line2 = address_dict.get("line2", "").strip()
    city = address_dict.get("city", "").strip()
    state = address_dict.get("state", "").strip()
    postal_code = address_dict.get("postal_code", "").strip()
    country_code = address_dict.get("country_code", "").strip().upper()

    parts: list[str] = []

    if line1:
        parts.append(line1)
    if line2:
        parts.append(line2)

    if country_code in ("AU", "NZ"):
        # "City STATE PostalCode"
        city_state_zip = " ".join(filter(None, [city, state, postal_code]))
        if city_state_zip:
            parts.append(city_state_zip)
    elif country_code == "US":
        # "City, STATE ZipCode"
        if city and state:
            parts.append(f"{city}, {state} {postal_code}".strip())
        elif city:
            parts.append(f"{city} {postal_code}".strip())
        elif state:
            parts.append(f"{state} {postal_code}".strip())
        elif postal_code:
            parts.append(postal_code)
    elif country_code == "GB":
        # "City PostalCode"
        if city:
            parts.append(city)
        if postal_code:
            parts.append(postal_code)
    else:
        # Generic fallback
        city_state_zip = ", ".join(filter(None, [city, state, postal_code]))
        if city_state_zip:
            parts.append(city_state_zip)

    return ", ".join(parts)
