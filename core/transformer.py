"""
AI transformation layer (BiFrost integration) and manual column-mapping
fallback for converting raw client CSV/Excel data into clean Google Business
Profile (GBP) records.
"""

from __future__ import annotations

import json
import logging
import re
import textwrap
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import pandas as pd
import requests

try:
    import phonenumbers
except ImportError:  # graceful degradation
    phonenumbers = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# GBP target fields
# ---------------------------------------------------------------------------

GBP_FIELDS: Dict[str, str] = {
    # Required
    "store_code": "Unique identifier for the location (internal use).",
    "business_name": "Official business / location name as displayed on GBP.",
    "primary_category": "Primary GBP category (must be a valid Google category).",
    "address_line_1": "Street address line 1.",
    "address_line_2": "Street address line 2 (suite, unit, floor, etc.).",
    "city": "City or locality.",
    "state": "State, province, or administrative region.",
    "postal_code": "ZIP / postal code.",
    "country_code": "ISO 3166-1 alpha-2 country code (e.g. US, GB, CA).",
    "phone": "Primary phone number in E.164 format (e.g. +14155551234).",
    "website": "Website URL (must include https://).",
    # Optional
    "secondary_categories": "Comma-separated list of additional GBP categories.",
    "description": "Business description (max 750 characters).",
    "hours_mon": "Monday hours (e.g. 09:00-17:00 or Closed).",
    "hours_tue": "Tuesday hours.",
    "hours_wed": "Wednesday hours.",
    "hours_thu": "Thursday hours.",
    "hours_fri": "Friday hours.",
    "hours_sat": "Saturday hours.",
    "hours_sun": "Sunday hours.",
    "service_area": "Service-area description (for SABs that hide address).",
    "opening_date": "Opening date in YYYY-MM-DD format.",
    "short_name": "GBP short name / vanity URL slug.",
    "labels": "Comma-separated internal labels.",
    "adwords_location_extensions_phone": "Phone for AdWords location extensions.",
    "is_service_area_business": "TRUE / FALSE - hides street address on GBP.",
    "logo_url": "URL to logo image.",
    "cover_photo_url": "URL to cover photo.",
    "profile_photo_url": "URL to profile photo.",
    "additional_photo_urls": "Comma-separated URLs of additional photos.",
    "latitude": "Latitude (decimal degrees).",
    "longitude": "Longitude (decimal degrees).",
    "place_id": "Google Place ID if known.",
}

GBP_REQUIRED_FIELDS: List[str] = [
    "store_code",
    "business_name",
    "primary_category",
    "address_line_1",
    "city",
    "state",
    "postal_code",
    "country_code",
    "phone",
    "website",
]

# ---------------------------------------------------------------------------
# BiFrost system prompt
# ---------------------------------------------------------------------------

BIFROST_SYSTEM_PROMPT: str = textwrap.dedent("""\
    You are BiFrost, a data-transformation engine.  Your sole purpose is to
    convert messy, inconsistent client CSV/spreadsheet data into clean,
    Google Business Profile (GBP) bulk-upload-ready JSON records.

    ── INPUT ──────────────────────────────────────────────────────────────
    You will receive the raw data as CSV text.  Column names will vary
    wildly between clients (e.g. "Store #", "Loc Name", "Ph", "Full Addr",
    etc.).  Your job is to understand intent and map them correctly.

    ── OUTPUT FORMAT ──────────────────────────────────────────────────────
    Respond with **only** valid JSON (no markdown fences, no commentary).
    The JSON must have this structure:

    {
      "records": [
        {
          "store_code": "...",
          "business_name": "...",
          "primary_category": "...",
          "address_line_1": "...",
          "address_line_2": "...",
          "city": "...",
          "state": "...",
          "postal_code": "...",
          "country_code": "...",
          "phone": "...",
          "website": "...",
          "secondary_categories": "...",
          "description": "...",
          "hours_mon": "...",
          "hours_tue": "...",
          "hours_wed": "...",
          "hours_thu": "...",
          "hours_fri": "...",
          "hours_sat": "...",
          "hours_sun": "...",
          "service_area": "...",
          "opening_date": "...",
          "short_name": "...",
          "labels": "...",
          "adwords_location_extensions_phone": "...",
          "is_service_area_business": "...",
          "logo_url": "...",
          "cover_photo_url": "...",
          "profile_photo_url": "...",
          "additional_photo_urls": "...",
          "latitude": "...",
          "longitude": "...",
          "place_id": "...",
          "_confidence": 0.0
        }
      ],
      "summary": {
        "total_rows_received": 0,
        "total_rows_output": 0,
        "rows_skipped": 0,
        "skip_reasons": [],
        "warnings": [],
        "column_mapping_used": {
          "<original_column>": "<gbp_field>"
        }
      }
    }

    ── TRANSFORMATION RULES ───────────────────────────────────────────────
    1.  **Never invent data.**  If a value is not present or cannot be
        inferred from the source row, leave the field as an empty string.
        Do NOT hallucinate phone numbers, addresses, categories, etc.

    2.  **Normalize whitespace.**  Trim leading/trailing whitespace.
        Collapse multiple internal spaces to one.

    3.  **Business names** – use Title Case.  Strip trailing punctuation
        artifacts but preserve legitimate punctuation (e.g. "McDonald's").

    4.  **Split composite addresses.**  If the source has a single "address"
        column, split it into address_line_1, address_line_2, city, state,
        postal_code.  Use your knowledge of address formats by country.

    5.  **Phone numbers** – output in E.164 format (e.g. +14155551234).
        If the country is ambiguous, assume US (+1).  Strip extensions.

    6.  **Websites** – ensure URLs begin with https://.  If the source has
        only a domain (e.g. "example.com"), prepend https://.

    7.  **Country codes** – output as ISO 3166-1 alpha-2 (US, GB, CA …).

    8.  **Hours** – normalize to HH:MM-HH:MM (24-hour) or "Closed".
        Multiple ranges for one day are separated by a comma
        (e.g. "09:00-12:00,13:00-17:00").

    9.  **Primary / secondary categories** – map to the closest valid
        Google Business Profile category.  If uncertain, keep the original
        text and add a warning.

    10. **Confidence score** – for every record, add a "_confidence" float
        between 0.0 and 1.0 indicating how confident you are that the
        mapping is correct.  Flag anything below 0.7 in summary.warnings.

    11. **Descriptions** – truncate to 750 characters if longer.

    12. **Booleans** – output as the string "TRUE" or "FALSE".

    13. **Dates** – output in YYYY-MM-DD format.

    14. **Latitude / Longitude** – output as decimal degrees strings.

    15. **Duplicates** – if two rows appear to be the same location,
        keep only the row with more complete data and note the duplicate
        in summary.warnings.

    16. **Skip rows** that contain no usable location data (e.g. header
        repeats, blank rows, summary rows).  Note them in skip_reasons.

    ── CRITICAL REMINDERS ─────────────────────────────────────────────────
    •  Output ONLY the JSON object.  No prose, no markdown.
    •  Every record must include all keys listed above (use "" for missing).
    •  The summary object is mandatory.
""")

# ---------------------------------------------------------------------------
# BiFrost API integration
# ---------------------------------------------------------------------------

_BIFROST_TIMEOUT_SECONDS: int = 120
_BIFROST_MAX_PAYLOAD_ROWS: int = 500  # chunk large files


def _chunk_dataframe(df: pd.DataFrame, chunk_size: int) -> List[pd.DataFrame]:
    """Split a DataFrame into chunks of *chunk_size* rows."""
    return [df.iloc[i : i + chunk_size] for i in range(0, len(df), chunk_size)]


def _call_bifrost_api(
    csv_payload: str,
    api_key: str,
    endpoint_url: str,
    timeout: int = _BIFROST_TIMEOUT_SECONDS,
) -> dict:
    """Low-level POST to the BiFrost chat/completions-style endpoint.

    Expects an OpenAI-compatible API (messages array, JSON response).
    """
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    body = {
        "model": "bifrost-transform-v1",
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": BIFROST_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    "Transform the following raw CSV data into clean GBP "
                    "records.  Respond with only the JSON object.\n\n"
                    f"{csv_payload}"
                ),
            },
        ],
        "temperature": 0.0,
        "max_tokens": 16_000,
    }

    response = requests.post(
        endpoint_url,
        headers=headers,
        json=body,
        timeout=timeout,
    )
    response.raise_for_status()

    resp_json = response.json()

    # Handle OpenAI-compatible response structure
    content: str = ""
    if "choices" in resp_json and resp_json["choices"]:
        message = resp_json["choices"][0].get("message", {})
        content = message.get("content", "")
    elif "content" in resp_json:
        # Direct content response (some API variants)
        content = resp_json["content"]
    else:
        raise ValueError(
            "Unexpected BiFrost API response structure: missing 'choices' or 'content'."
        )

    # Strip markdown fences if the model included them despite instructions
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)

    return json.loads(content)


def _merge_summaries(summaries: List[dict]) -> dict:
    """Merge multiple chunk summaries into one."""
    merged: dict = {
        "total_rows_received": 0,
        "total_rows_output": 0,
        "rows_skipped": 0,
        "skip_reasons": [],
        "warnings": [],
        "column_mapping_used": {},
    }
    for s in summaries:
        merged["total_rows_received"] += s.get("total_rows_received", 0)
        merged["total_rows_output"] += s.get("total_rows_output", 0)
        merged["rows_skipped"] += s.get("rows_skipped", 0)
        merged["skip_reasons"].extend(s.get("skip_reasons", []))
        merged["warnings"].extend(s.get("warnings", []))
        merged["column_mapping_used"].update(s.get("column_mapping_used", {}))
    return merged


def transform_with_bifrost(
    raw_df: pd.DataFrame,
    api_key: str,
    endpoint_url: str,
    timeout: int = _BIFROST_TIMEOUT_SECONDS,
) -> Tuple[pd.DataFrame, dict]:
    """Send *raw_df* through the BiFrost AI transformation API.

    Parameters
    ----------
    raw_df : pd.DataFrame
        The raw, untransformed client data.
    api_key : str
        Bearer token / API key for the BiFrost endpoint.
    endpoint_url : str
        Full URL of the BiFrost API (e.g. ``https://api.bifrost.example/v1/chat/completions``).
    timeout : int, optional
        Per-request timeout in seconds.

    Returns
    -------
    tuple[pd.DataFrame, dict]
        A clean DataFrame with GBP columns and a summary/warnings dict.

    Raises
    ------
    RuntimeError
        If the API call fails and no fallback is possible.
    """
    all_records: List[dict] = []
    all_summaries: List[dict] = []

    chunks = _chunk_dataframe(raw_df, _BIFROST_MAX_PAYLOAD_ROWS)

    for idx, chunk in enumerate(chunks):
        csv_text = chunk.to_csv(index=False)
        logger.info(
            "BiFrost: sending chunk %d/%d (%d rows)",
            idx + 1,
            len(chunks),
            len(chunk),
        )

        try:
            result = _call_bifrost_api(csv_text, api_key, endpoint_url, timeout)
        except requests.exceptions.Timeout:
            logger.warning(
                "BiFrost: timeout on chunk %d – falling back to manual mapping.",
                idx + 1,
            )
            raise RuntimeError(
                f"BiFrost API timed out on chunk {idx + 1}/{len(chunks)}. "
                "Please use manual column mapping instead."
            )
        except requests.exceptions.HTTPError as exc:
            logger.warning("BiFrost: HTTP error on chunk %d: %s", idx + 1, exc)
            raise RuntimeError(
                f"BiFrost API returned an error on chunk {idx + 1}/{len(chunks)}: {exc}. "
                "Please use manual column mapping instead."
            )
        except (json.JSONDecodeError, ValueError, KeyError) as exc:
            logger.warning(
                "BiFrost: malformed response on chunk %d: %s", idx + 1, exc
            )
            raise RuntimeError(
                f"BiFrost returned an unparseable response on chunk {idx + 1}: {exc}. "
                "Please use manual column mapping instead."
            )
        except requests.exceptions.RequestException as exc:
            logger.warning("BiFrost: connection error on chunk %d: %s", idx + 1, exc)
            raise RuntimeError(
                f"BiFrost API connection failed on chunk {idx + 1}: {exc}. "
                "Please use manual column mapping instead."
            )

        records = result.get("records", [])
        summary = result.get("summary", {})

        all_records.extend(records)
        all_summaries.append(summary)

    if not all_records:
        merged_summary = _merge_summaries(all_summaries) if all_summaries else {}
        merged_summary.setdefault("warnings", []).append(
            "BiFrost returned zero records."
        )
        return pd.DataFrame(columns=list(GBP_FIELDS.keys())), merged_summary

    clean_df = pd.DataFrame(all_records)

    # Ensure every expected column exists (fill missing with "")
    for field in GBP_FIELDS:
        if field not in clean_df.columns:
            clean_df[field] = ""

    # Reorder columns: GBP fields first, then any extras (_confidence, etc.)
    ordered_cols = list(GBP_FIELDS.keys()) + [
        c for c in clean_df.columns if c not in GBP_FIELDS
    ]
    clean_df = clean_df[[c for c in ordered_cols if c in clean_df.columns]]

    merged_summary = _merge_summaries(all_summaries)
    return clean_df, merged_summary


# ---------------------------------------------------------------------------
# Manual column-mapping fallback
# ---------------------------------------------------------------------------


def get_column_mapping_ui(raw_columns: List[str]) -> Dict[str, str]:
    """Return a best-guess mapping from *raw_columns* to GBP field names.

    The caller (Streamlit UI) can present this as a pre-filled form for the
    user to review and adjust.  The returned dict maps
    ``{raw_column_name: gbp_field_name_or_empty_string}``.
    """
    # Normalised alias -> GBP field
    _ALIAS_MAP: Dict[str, str] = {
        # store_code
        "store_code": "store_code",
        "store code": "store_code",
        "store #": "store_code",
        "store number": "store_code",
        "store_number": "store_code",
        "store id": "store_code",
        "store_id": "store_code",
        "location_id": "store_code",
        "location id": "store_code",
        "location_code": "store_code",
        "location code": "store_code",
        "loc_id": "store_code",
        "loc id": "store_code",
        "loc #": "store_code",
        "id": "store_code",
        "code": "store_code",
        # business_name
        "business_name": "business_name",
        "business name": "business_name",
        "name": "business_name",
        "location_name": "business_name",
        "location name": "business_name",
        "loc_name": "business_name",
        "loc name": "business_name",
        "company": "business_name",
        "company_name": "business_name",
        "company name": "business_name",
        "dba": "business_name",
        "doing business as": "business_name",
        "listing name": "business_name",
        "listing_name": "business_name",
        # primary_category
        "primary_category": "primary_category",
        "primary category": "primary_category",
        "category": "primary_category",
        "main category": "primary_category",
        "main_category": "primary_category",
        "business_category": "primary_category",
        "business category": "primary_category",
        "type": "primary_category",
        "business type": "primary_category",
        "business_type": "primary_category",
        # secondary_categories
        "secondary_categories": "secondary_categories",
        "secondary categories": "secondary_categories",
        "additional categories": "secondary_categories",
        "additional_categories": "secondary_categories",
        "other categories": "secondary_categories",
        # address_line_1
        "address_line_1": "address_line_1",
        "address line 1": "address_line_1",
        "address1": "address_line_1",
        "address 1": "address_line_1",
        "street": "address_line_1",
        "street_address": "address_line_1",
        "street address": "address_line_1",
        "addr1": "address_line_1",
        "addr 1": "address_line_1",
        "address": "address_line_1",
        # address_line_2
        "address_line_2": "address_line_2",
        "address line 2": "address_line_2",
        "address2": "address_line_2",
        "address 2": "address_line_2",
        "suite": "address_line_2",
        "unit": "address_line_2",
        "apt": "address_line_2",
        "floor": "address_line_2",
        "addr2": "address_line_2",
        "addr 2": "address_line_2",
        # city
        "city": "city",
        "locality": "city",
        "town": "city",
        "municipality": "city",
        # state
        "state": "state",
        "state_province": "state",
        "state/province": "state",
        "province": "state",
        "region": "state",
        "administrative_area": "state",
        "administrative area": "state",
        # postal_code
        "postal_code": "postal_code",
        "postal code": "postal_code",
        "zip": "postal_code",
        "zip_code": "postal_code",
        "zip code": "postal_code",
        "zipcode": "postal_code",
        "postcode": "postal_code",
        "post code": "postal_code",
        # country_code
        "country_code": "country_code",
        "country code": "country_code",
        "country": "country_code",
        "region_code": "country_code",
        # phone
        "phone": "phone",
        "phone_number": "phone",
        "phone number": "phone",
        "primary_phone": "phone",
        "primary phone": "phone",
        "tel": "phone",
        "telephone": "phone",
        "ph": "phone",
        "mobile": "phone",
        "cell": "phone",
        # website
        "website": "website",
        "url": "website",
        "web": "website",
        "website_url": "website",
        "website url": "website",
        "site": "website",
        "homepage": "website",
        "web_address": "website",
        "web address": "website",
        # description
        "description": "description",
        "desc": "description",
        "bio": "description",
        "about": "description",
        "business_description": "description",
        "business description": "description",
        # hours
        "hours_mon": "hours_mon",
        "monday": "hours_mon",
        "mon": "hours_mon",
        "hours_tue": "hours_tue",
        "tuesday": "hours_tue",
        "tue": "hours_tue",
        "hours_wed": "hours_wed",
        "wednesday": "hours_wed",
        "wed": "hours_wed",
        "hours_thu": "hours_thu",
        "thursday": "hours_thu",
        "thu": "hours_thu",
        "hours_fri": "hours_fri",
        "friday": "hours_fri",
        "fri": "hours_fri",
        "hours_sat": "hours_sat",
        "saturday": "hours_sat",
        "sat": "hours_sat",
        "hours_sun": "hours_sun",
        "sunday": "hours_sun",
        "sun": "hours_sun",
        # service area
        "service_area": "service_area",
        "service area": "service_area",
        # opening_date
        "opening_date": "opening_date",
        "opening date": "opening_date",
        "open date": "opening_date",
        "open_date": "opening_date",
        # short_name
        "short_name": "short_name",
        "short name": "short_name",
        "vanity_url": "short_name",
        "vanity url": "short_name",
        # labels
        "labels": "labels",
        "label": "labels",
        "tags": "labels",
        "tag": "labels",
        # adwords
        "adwords_location_extensions_phone": "adwords_location_extensions_phone",
        "adwords phone": "adwords_location_extensions_phone",
        # SAB flag
        "is_service_area_business": "is_service_area_business",
        "service area business": "is_service_area_business",
        "sab": "is_service_area_business",
        "hide address": "is_service_area_business",
        "hide_address": "is_service_area_business",
        # photos
        "logo_url": "logo_url",
        "logo": "logo_url",
        "cover_photo_url": "cover_photo_url",
        "cover photo": "cover_photo_url",
        "cover_photo": "cover_photo_url",
        "profile_photo_url": "profile_photo_url",
        "profile photo": "profile_photo_url",
        "profile_photo": "profile_photo_url",
        "additional_photo_urls": "additional_photo_urls",
        "additional photos": "additional_photo_urls",
        "photos": "additional_photo_urls",
        # lat/lng
        "latitude": "latitude",
        "lat": "latitude",
        "longitude": "longitude",
        "lng": "longitude",
        "lon": "longitude",
        "long": "longitude",
        # place_id
        "place_id": "place_id",
        "place id": "place_id",
        "google_place_id": "place_id",
        "google place id": "place_id",
    }

    mapping: Dict[str, str] = {}
    used_gbp_fields: set[str] = set()

    for raw_col in raw_columns:
        normalised = raw_col.strip().lower().replace("_", " ").replace("-", " ")
        # Also try the original lowered with underscores preserved
        normalised_underscore = raw_col.strip().lower()

        matched_field = _ALIAS_MAP.get(normalised) or _ALIAS_MAP.get(
            normalised_underscore
        )

        if matched_field and matched_field not in used_gbp_fields:
            mapping[raw_col] = matched_field
            used_gbp_fields.add(matched_field)
        else:
            mapping[raw_col] = ""  # unmatched – user must map manually

    return mapping


def apply_column_mapping(
    raw_df: pd.DataFrame,
    mapping: Dict[str, str],
) -> pd.DataFrame:
    """Apply a user-confirmed column mapping and return a GBP-shaped DataFrame.

    Parameters
    ----------
    raw_df : pd.DataFrame
        The original uploaded data.
    mapping : dict
        ``{raw_column_name: gbp_field_name}`` – empty strings are ignored.

    Returns
    -------
    pd.DataFrame
        DataFrame with GBP columns.  Unmapped GBP fields are present but empty.
    """
    # Build rename dict (skip unmapped columns)
    rename = {raw: gbp for raw, gbp in mapping.items() if gbp}

    # Select only the mapped columns, rename them
    mapped_cols = [c for c in raw_df.columns if c in rename]
    clean_df = raw_df[mapped_cols].rename(columns=rename).copy()

    # Ensure every GBP field exists
    for field in GBP_FIELDS:
        if field not in clean_df.columns:
            clean_df[field] = ""

    # Reorder
    clean_df = clean_df[list(GBP_FIELDS.keys())]

    # Convert everything to string and fill NaN
    clean_df = clean_df.astype(str).replace("nan", "")

    # Basic normalization on the mapped data
    clean_df = apply_basic_normalization(clean_df)

    return clean_df


# ---------------------------------------------------------------------------
# Basic normalization (works on an already-GBP-shaped DataFrame)
# ---------------------------------------------------------------------------

_PHONE_DIGITS_RE = re.compile(r"[^\d+]")
_MULTI_SPACE_RE = re.compile(r"\s{2,}")


def _normalize_phone(raw: str) -> str:
    """Best-effort phone normalization to E.164.

    Uses the ``phonenumbers`` library when available; falls back to simple
    digit extraction with a +1 prefix assumption.
    """
    raw = raw.strip()
    if not raw:
        return ""

    if phonenumbers is not None:
        try:
            parsed = phonenumbers.parse(raw, "US")
            if phonenumbers.is_valid_number(parsed):
                return phonenumbers.format_number(
                    parsed, phonenumbers.PhoneNumberFormat.E164
                )
        except phonenumbers.NumberParseException:
            pass

    # Fallback: strip non-digits, prepend +1 if needed
    digits = re.sub(r"[^\d]", "", raw)
    if not digits:
        return raw  # return original if we can't parse at all

    if len(digits) == 10:
        return f"+1{digits}"
    if len(digits) == 11 and digits.startswith("1"):
        return f"+{digits}"
    if not raw.startswith("+"):
        return f"+{digits}"
    return f"+{digits}"


def _normalize_url(raw: str) -> str:
    """Ensure a URL starts with https://."""
    raw = raw.strip()
    if not raw:
        return ""

    # Already has a scheme
    parsed = urlparse(raw)
    if parsed.scheme and parsed.scheme in ("http", "https"):
        if parsed.scheme == "http":
            return "https" + raw[4:]  # http -> https
        return raw

    # Bare domain or path – prepend https://
    return f"https://{raw}"


def _title_case_business_name(name: str) -> str:
    """Title-case a business name while respecting common patterns.

    Preserves all-caps short words (LLC, DBA, PC, etc.) and possessives.
    """
    name = name.strip()
    if not name:
        return ""

    # Preserve known uppercase tokens
    _PRESERVE_UPPER = {
        "LLC", "INC", "LTD", "LP", "LLP", "PC", "PA", "DBA", "USA",
        "UK", "US", "NY", "LA", "DC", "ATM", "BBQ", "HVAC", "IT", "HR",
    }

    words = name.split()
    result: list[str] = []
    for word in words:
        upper = word.upper().rstrip(".,;:")
        if upper in _PRESERVE_UPPER:
            result.append(word.upper())
        else:
            result.append(word.capitalize())
    return " ".join(result)


def apply_basic_normalization(df: pd.DataFrame) -> pd.DataFrame:
    """Apply lightweight normalization to a GBP-shaped DataFrame.

    Performs:
    - Whitespace trimming and collapsing on all columns
    - Title-casing on business_name
    - Phone normalization toward E.164
    - URL https:// enforcement on website and photo URL columns
    """
    out = df.copy()

    # --- Whitespace normalization across every column ---
    for col in out.columns:
        out[col] = (
            out[col]
            .astype(str)
            .replace("nan", "")
            .str.strip()
            .str.replace(_MULTI_SPACE_RE, " ", regex=True)
        )

    # --- Business name title case ---
    if "business_name" in out.columns:
        out["business_name"] = out["business_name"].apply(_title_case_business_name)

    # --- Phone normalization ---
    phone_cols = [c for c in out.columns if "phone" in c.lower()]
    for col in phone_cols:
        out[col] = out[col].apply(_normalize_phone)

    # --- URL normalization ---
    url_cols = [
        c
        for c in out.columns
        if c
        in {
            "website",
            "logo_url",
            "cover_photo_url",
            "profile_photo_url",
            "additional_photo_urls",
        }
    ]
    for col in url_cols:
        out[col] = out[col].apply(_normalize_url)

    # --- Trim description to 750 chars ---
    if "description" in out.columns:
        out["description"] = out["description"].str[:750]

    # --- Boolean normalization ---
    if "is_service_area_business" in out.columns:
        out["is_service_area_business"] = (
            out["is_service_area_business"]
            .str.upper()
            .replace({"YES": "TRUE", "Y": "TRUE", "1": "TRUE", "NO": "FALSE", "N": "FALSE", "0": "FALSE"})
        )

    return out


# Alias used by the Upload & Transform page
def auto_detect_mapping(raw_columns: List[str]) -> Dict[str, str]:
    """Alias for get_column_mapping_ui – returns {raw_col: gbp_field} mapping."""
    return get_column_mapping_ui(raw_columns)
