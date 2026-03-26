"""
GBP bulk-upload template generation.

Produces downloadable CSV and XLSX templates pre-populated with column headers,
example data, and validation hints so users can fill in their listings offline.
"""

from __future__ import annotations

import io
import logging
from collections import OrderedDict
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Column definitions
# ---------------------------------------------------------------------------

# Each entry: (column_name, description, example_value, hint)
GBP_TEMPLATE_COLUMNS: list[dict[str, str]] = [
    {
        "column": "store_code",
        "description": "Unique identifier for each location",
        "example": "STORE-001",
        "hint": "Required. Alphanumeric, max 64 chars.",
    },
    {
        "column": "business_name",
        "description": "Name of the business as displayed on Google",
        "example": "Acme Electronics Sydney CBD",
        "hint": "Required. Must match real-world signage.",
    },
    {
        "column": "address_line_1",
        "description": "Street address",
        "example": "123 George Street",
        "hint": "Required. No PO Boxes.",
    },
    {
        "column": "address_line_2",
        "description": "Suite, unit, floor (optional)",
        "example": "Suite 4, Level 2",
        "hint": "Optional.",
    },
    {
        "column": "city",
        "description": "City or suburb",
        "example": "Sydney",
        "hint": "Required.",
    },
    {
        "column": "state",
        "description": "State / province abbreviation",
        "example": "NSW",
        "hint": "Required. Use standard abbreviation (e.g. NSW, VIC, CA, NY).",
    },
    {
        "column": "postal_code",
        "description": "Postal / ZIP code",
        "example": "2000",
        "hint": "Required. AU=4 digits, US=5 or 5+4 digits.",
    },
    {
        "column": "country_code",
        "description": "ISO 3166-1 alpha-2 country code",
        "example": "AU",
        "hint": "Required. Two-letter code (AU, US, GB, NZ, etc.).",
    },
    {
        "column": "primary_phone",
        "description": "Primary business phone number",
        "example": "+61 2 9876 5432",
        "hint": "Required. Include country code or local format.",
    },
    {
        "column": "additional_phones",
        "description": "Additional phone numbers (comma-separated)",
        "example": "+61 412 345 678",
        "hint": "Optional. Comma-separated E.164 numbers.",
    },
    {
        "column": "website",
        "description": "Business website URL",
        "example": "https://www.acme-electronics.com.au/sydney",
        "hint": "Optional. Must start with http:// or https://.",
    },
    {
        "column": "primary_category",
        "description": "Primary GBP business category",
        "example": "Electronics Store",
        "hint": "Required. Must be a valid GBP category.",
    },
    {
        "column": "additional_categories",
        "description": "Extra categories (comma-separated)",
        "example": "Computer Store, Mobile Phone Shop",
        "hint": "Optional. Comma-separated valid GBP categories.",
    },
    {
        "column": "description",
        "description": "Business description",
        "example": "Sydney's premier electronics retailer offering the latest gadgets, computers, and accessories since 2005.",
        "hint": "Optional. Max 750 chars. No URLs or HTML.",
    },
    {
        "column": "opening_date",
        "description": "Date the business opened",
        "example": "2005-03-15",
        "hint": "Optional. YYYY-MM-DD format.",
    },
    {
        "column": "hours_mon",
        "description": "Monday operating hours",
        "example": "09:00-17:30",
        "hint": "HH:MM-HH:MM, 'closed', or '24hrs'.",
    },
    {
        "column": "hours_tue",
        "description": "Tuesday operating hours",
        "example": "09:00-17:30",
        "hint": "HH:MM-HH:MM, 'closed', or '24hrs'.",
    },
    {
        "column": "hours_wed",
        "description": "Wednesday operating hours",
        "example": "09:00-17:30",
        "hint": "HH:MM-HH:MM, 'closed', or '24hrs'.",
    },
    {
        "column": "hours_thu",
        "description": "Thursday operating hours",
        "example": "09:00-21:00",
        "hint": "HH:MM-HH:MM, 'closed', or '24hrs'.",
    },
    {
        "column": "hours_fri",
        "description": "Friday operating hours",
        "example": "09:00-21:00",
        "hint": "HH:MM-HH:MM, 'closed', or '24hrs'.",
    },
    {
        "column": "hours_sat",
        "description": "Saturday operating hours",
        "example": "10:00-17:00",
        "hint": "HH:MM-HH:MM, 'closed', or '24hrs'.",
    },
    {
        "column": "hours_sun",
        "description": "Sunday operating hours",
        "example": "10:00-16:00",
        "hint": "HH:MM-HH:MM, 'closed', or '24hrs'.",
    },
    {
        "column": "special_hours",
        "description": "Special/holiday hours",
        "example": "2026-12-25:closed;2026-12-26:10:00-16:00",
        "hint": "Optional. date:hours pairs separated by semicolons.",
    },
    {
        "column": "latitude",
        "description": "Latitude coordinate",
        "example": "-33.8688",
        "hint": "Optional. Decimal degrees, -90 to 90.",
    },
    {
        "column": "longitude",
        "description": "Longitude coordinate",
        "example": "151.2093",
        "hint": "Optional. Decimal degrees, -180 to 180.",
    },
    {
        "column": "place_id",
        "description": "Google Place ID if known",
        "example": "",
        "hint": "Optional. Starts with 'ChIJ'.",
    },
    {
        "column": "labels",
        "description": "Internal labels for grouping/filtering",
        "example": "flagship, cbd",
        "hint": "Optional. Comma-separated labels.",
    },
    {
        "column": "photo_url_logo",
        "description": "URL or path to logo image",
        "example": "https://example.com/logo.png",
        "hint": "Optional. PNG/JPG, min 250x250 px.",
    },
    {
        "column": "photo_url_cover",
        "description": "URL or path to cover photo",
        "example": "https://example.com/cover.jpg",
        "hint": "Optional. PNG/JPG, 16:9 recommended.",
    },
    {
        "column": "photo_urls_additional",
        "description": "Additional photo URLs (comma-separated)",
        "example": "https://example.com/photo1.jpg, https://example.com/photo2.jpg",
        "hint": "Optional. Comma-separated URLs.",
    },
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_example_row() -> dict[str, str]:
    """Return a sample ecommerce data row matching GBP template columns.

    Returns:
        An :class:`OrderedDict` keyed by column name with realistic example
        values for an electronics retailer.
    """
    return OrderedDict(
        (col["column"], col["example"]) for col in GBP_TEMPLATE_COLUMNS
    )


def get_hints_row() -> dict[str, str]:
    """Return validation hints for each column.

    Returns:
        An :class:`OrderedDict` keyed by column name with hint strings
        describing expected format and constraints.
    """
    return OrderedDict(
        (col["column"], col["hint"]) for col in GBP_TEMPLATE_COLUMNS
    )


def _column_names() -> list[str]:
    """Return just the column names in order."""
    return [col["column"] for col in GBP_TEMPLATE_COLUMNS]


# ---------------------------------------------------------------------------
# CSV template
# ---------------------------------------------------------------------------

def generate_template_csv() -> bytes:
    """Generate a blank CSV template with all GBP column headers.

    The output contains three rows:
    1. Column headers
    2. A filled example row
    3. A validation-hints row (prefixed with ``#`` in the store_code field)

    Returns:
        UTF-8-encoded CSV bytes, ready for download.
    """
    columns = _column_names()
    example = get_example_row()
    hints = get_hints_row()

    # Mark hints row so it is easy to identify and strip later
    hints_row = dict(hints)
    hints_row["store_code"] = "# HINTS"

    df = pd.DataFrame([example, hints_row], columns=columns)

    buffer = io.BytesIO()
    df.to_csv(buffer, index=False, encoding="utf-8")
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# XLSX template
# ---------------------------------------------------------------------------

def generate_template_xlsx() -> bytes:
    """Generate an XLSX template with multiple sheets.

    Sheets included:

    - **Main Listing Data** -- all GBP columns with an example row and a
      column-description header row.
    - **Operating Hours** -- a convenience sheet for entering weekly and
      special hours.
    - **Products & Services** -- columns for products/services per location.
    - **Photos** -- columns for associating photo URLs with locations.

    Returns:
        XLSX file bytes (``openpyxl`` engine), ready for download.
    """
    buffer = io.BytesIO()

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:  # type: ignore[arg-type]
        # ---- Sheet 1: Main Listing Data ----
        columns = _column_names()
        example = get_example_row()
        hints = get_hints_row()
        descriptions = OrderedDict(
            (col["column"], col["description"]) for col in GBP_TEMPLATE_COLUMNS
        )

        main_df = pd.DataFrame(
            [descriptions, example, hints],
            columns=columns,
        )
        main_df.index = ["Description", "Example", "Hints"]
        main_df.to_excel(writer, sheet_name="Main Listing Data", index=True)

        # ---- Sheet 2: Operating Hours ----
        hours_columns = [
            "store_code",
            "day",
            "open_time",
            "close_time",
            "is_closed",
            "is_24hrs",
        ]
        hours_example_rows = [
            {
                "store_code": "STORE-001", "day": "Monday",
                "open_time": "09:00", "close_time": "17:30",
                "is_closed": "No", "is_24hrs": "No",
            },
            {
                "store_code": "STORE-001", "day": "Tuesday",
                "open_time": "09:00", "close_time": "17:30",
                "is_closed": "No", "is_24hrs": "No",
            },
            {
                "store_code": "STORE-001", "day": "Wednesday",
                "open_time": "09:00", "close_time": "17:30",
                "is_closed": "No", "is_24hrs": "No",
            },
            {
                "store_code": "STORE-001", "day": "Thursday",
                "open_time": "09:00", "close_time": "21:00",
                "is_closed": "No", "is_24hrs": "No",
            },
            {
                "store_code": "STORE-001", "day": "Friday",
                "open_time": "09:00", "close_time": "21:00",
                "is_closed": "No", "is_24hrs": "No",
            },
            {
                "store_code": "STORE-001", "day": "Saturday",
                "open_time": "10:00", "close_time": "17:00",
                "is_closed": "No", "is_24hrs": "No",
            },
            {
                "store_code": "STORE-001", "day": "Sunday",
                "open_time": "10:00", "close_time": "16:00",
                "is_closed": "No", "is_24hrs": "No",
            },
        ]
        hours_df = pd.DataFrame(hours_example_rows, columns=hours_columns)
        hours_df.to_excel(writer, sheet_name="Operating Hours", index=False)

        # ---- Sheet 3: Products & Services ----
        ps_columns = [
            "store_code",
            "item_type",
            "item_name",
            "item_description",
            "price",
            "currency",
            "url",
        ]
        ps_examples = [
            {
                "store_code": "STORE-001",
                "item_type": "Product",
                "item_name": "Wireless Earbuds Pro",
                "item_description": "Noise-cancelling wireless earbuds with 24hr battery",
                "price": "249.00",
                "currency": "AUD",
                "url": "https://www.acme-electronics.com.au/earbuds-pro",
            },
            {
                "store_code": "STORE-001",
                "item_type": "Service",
                "item_name": "Device Setup & Configuration",
                "item_description": "Professional setup for laptops, phones, and smart home devices",
                "price": "79.00",
                "currency": "AUD",
                "url": "",
            },
        ]
        ps_df = pd.DataFrame(ps_examples, columns=ps_columns)
        ps_df.to_excel(writer, sheet_name="Products & Services", index=False)

        # ---- Sheet 4: Photos ----
        photo_columns = [
            "store_code",
            "photo_type",
            "photo_url",
            "description",
        ]
        photo_examples = [
            {
                "store_code": "STORE-001",
                "photo_type": "LOGO",
                "photo_url": "https://example.com/logo.png",
                "description": "Company logo",
            },
            {
                "store_code": "STORE-001",
                "photo_type": "COVER",
                "photo_url": "https://example.com/storefront.jpg",
                "description": "Store front view",
            },
            {
                "store_code": "STORE-001",
                "photo_type": "INTERIOR",
                "photo_url": "https://example.com/interior.jpg",
                "description": "Main showroom floor",
            },
        ]
        photo_df = pd.DataFrame(photo_examples, columns=photo_columns)
        photo_df.to_excel(writer, sheet_name="Photos", index=False)

    return buffer.getvalue()
