"""Validation engine for Google Business Profile listing data.

Uses Pydantic v2 models with custom validators to enforce GBP data
quality rules. Validates phone numbers (E.164), country codes (ISO 3166-1),
URLs, business hours, and text content policies.
"""

from __future__ import annotations

import re
from datetime import datetime, time
from enum import Enum
from typing import Any, Optional

import pandas as pd
import phonenumbers
import pycountry
from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    ValidationError,
    field_validator,
    model_validator,
)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_PHONE_PATTERN = re.compile(
    r"(\+?\d[\d\-\s()]{6,}\d)"
)
_URL_PATTERN = re.compile(
    r"https?://[^\s]+"
)
_TIME_24H = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_OPENING_DATE_FMT = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Postal-code patterns keyed by ISO alpha-2 country code.
# Covers the most common formats; unknown countries pass through.
_POSTAL_CODE_PATTERNS: dict[str, re.Pattern] = {
    "US": re.compile(r"^\d{5}(-\d{4})?$"),
    "CA": re.compile(r"^[A-Za-z]\d[A-Za-z]\s?\d[A-Za-z]\d$"),
    "GB": re.compile(
        r"^[A-Za-z]{1,2}\d[A-Za-z\d]?\s?\d[A-Za-z]{2}$"
    ),
    "DE": re.compile(r"^\d{5}$"),
    "FR": re.compile(r"^\d{5}$"),
    "AU": re.compile(r"^\d{4}$"),
    "JP": re.compile(r"^\d{3}-?\d{4}$"),
    "IN": re.compile(r"^\d{6}$"),
    "BR": re.compile(r"^\d{5}-?\d{3}$"),
    "NL": re.compile(r"^\d{4}\s?[A-Za-z]{2}$"),
    "IT": re.compile(r"^\d{5}$"),
    "ES": re.compile(r"^\d{5}$"),
    "MX": re.compile(r"^\d{5}$"),
}

MAX_SECONDARY_CATEGORIES = 9
MAX_DESCRIPTION_LENGTH = 750
MAX_SHORT_DESCRIPTION_LENGTH = 250
MIN_BUSINESS_NAME_LENGTH = 3
MAX_BUSINESS_NAME_LENGTH = 100


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _is_all_caps(text: str) -> bool:
    """Return True if the alphabetic portion of *text* is entirely uppercase."""
    alpha_chars = [c for c in text if c.isalpha()]
    if len(alpha_chars) < 2:
        return False
    return all(c.isupper() for c in alpha_chars)


def _parse_time(raw: str) -> time:
    """Parse an HH:MM string into a ``datetime.time``."""
    match = _TIME_24H.match(raw.strip())
    if not match:
        raise ValueError(f"Invalid 24-hour time format: '{raw}'. Expected HH:MM.")
    return time(int(match.group(1)), int(match.group(2)))


def _validate_hours_block(hours: dict[str, Any]) -> list[str]:
    """Validate a single day's hours entry.

    Expected shape::

        {"day": "Monday", "open": "09:00", "close": "17:00"}

    Returns a list of error messages (empty if valid).
    """
    errors: list[str] = []
    day = hours.get("day", "unknown")

    open_raw = hours.get("open")
    close_raw = hours.get("close")

    if open_raw is None or close_raw is None:
        errors.append(f"{day}: both 'open' and 'close' times are required.")
        return errors

    try:
        open_time = _parse_time(str(open_raw))
    except ValueError as exc:
        errors.append(f"{day} open: {exc}")
        open_time = None

    try:
        close_time = _parse_time(str(close_raw))
    except ValueError as exc:
        errors.append(f"{day} close: {exc}")
        close_time = None

    if open_time is not None and close_time is not None:
        if close_time <= open_time:
            errors.append(
                f"{day}: closing time ({close_raw}) must be after "
                f"opening time ({open_raw})."
            )

    return errors


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ValidationStatus(str, Enum):
    VALID = "valid"
    WARNING = "warning"
    ERROR = "error"
    NEEDS_REVIEW = "needs_review"


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------


class ValidationResult(BaseModel):
    """Aggregated validation outcome for a single listing record."""

    status: ValidationStatus = ValidationStatus.VALID
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    field_statuses: dict[str, ValidationStatus] = Field(default_factory=dict)

    def _resolve_status(self) -> None:
        """Recompute the top-level status from errors / warnings."""
        if self.errors:
            self.status = ValidationStatus.ERROR
        elif self.warnings:
            self.status = ValidationStatus.WARNING
        else:
            self.status = ValidationStatus.VALID

    def add_error(self, field: str, message: str) -> None:
        self.errors.append(message)
        self.field_statuses[field] = ValidationStatus.ERROR
        self._resolve_status()

    def add_warning(self, field: str, message: str) -> None:
        self.warnings.append(message)
        if self.field_statuses.get(field) != ValidationStatus.ERROR:
            self.field_statuses[field] = ValidationStatus.WARNING
        self._resolve_status()

    def mark_needs_review(self, field: str, message: str) -> None:
        self.warnings.append(message)
        if field not in self.field_statuses:
            self.field_statuses[field] = ValidationStatus.NEEDS_REVIEW
        if self.status == ValidationStatus.VALID:
            self.status = ValidationStatus.NEEDS_REVIEW


# ---------------------------------------------------------------------------
# Pydantic model
# ---------------------------------------------------------------------------


class GBPListing(BaseModel):
    """Pydantic v2 model representing a single Google Business Profile listing."""

    # -- Required fields -----------------------------------------------------
    store_code: str
    business_name: str
    primary_category: str
    address_line_1: str
    city: str
    state: str
    postal_code: str
    country_code: str
    primary_phone: str
    website: str

    # -- Optional fields -----------------------------------------------------
    address_line_2: Optional[str] = None
    secondary_categories: Optional[list[str]] = None
    description: Optional[str] = None
    short_description: Optional[str] = None
    opening_date: Optional[str] = None
    labels: Optional[list[str]] = None
    regular_hours: Optional[list[dict[str, Any]]] = None
    special_hours: Optional[list[dict[str, Any]]] = None
    service_area_places: Optional[list[str]] = None
    is_service_area_business: Optional[bool] = None
    online_ordering_url: Optional[str] = None
    appointment_url: Optional[str] = None
    products: Optional[list[dict[str, Any]]] = None
    services: Optional[list[dict[str, Any]]] = None
    attributes: Optional[dict[str, Any]] = None
    logo_url: Optional[str] = None
    cover_photo_url: Optional[str] = None
    additional_photo_urls: Optional[list[str]] = None

    # -- Field validators (pydantic v2 style) --------------------------------

    @field_validator("business_name")
    @classmethod
    def validate_business_name(cls, value: str) -> str:
        if len(value) < MIN_BUSINESS_NAME_LENGTH:
            raise ValueError(
                f"Business name must be at least {MIN_BUSINESS_NAME_LENGTH} characters "
                f"(got {len(value)})."
            )
        if len(value) > MAX_BUSINESS_NAME_LENGTH:
            raise ValueError(
                f"Business name must be at most {MAX_BUSINESS_NAME_LENGTH} characters "
                f"(got {len(value)})."
            )
        if _is_all_caps(value):
            raise ValueError(
                "Business name must not be in ALL CAPS. "
                "Use proper title or sentence case."
            )
        return value

    @field_validator("primary_phone")
    @classmethod
    def validate_primary_phone(cls, value: str) -> str:
        try:
            parsed = phonenumbers.parse(value, None)
        except phonenumbers.NumberParseException as exc:
            raise ValueError(
                f"Primary phone is not a valid E.164 number: {exc}"
            ) from exc
        if not phonenumbers.is_valid_number(parsed):
            raise ValueError(
                f"Primary phone '{value}' is not a valid phone number."
            )
        # Normalise to E.164 for downstream consumers.
        return phonenumbers.format_number(
            parsed, phonenumbers.PhoneNumberFormat.E164
        )

    @field_validator("website")
    @classmethod
    def validate_website(cls, value: str) -> str:
        if not re.match(r"^https?://", value):
            raise ValueError(
                "Website must start with http:// or https://."
            )
        # Leverage Pydantic's HttpUrl for deeper structural checks.
        try:
            HttpUrl(value)
        except Exception as exc:
            raise ValueError(f"Website is not a valid URL: {exc}") from exc
        return value

    @field_validator("country_code")
    @classmethod
    def validate_country_code(cls, value: str) -> str:
        code = value.strip().upper()
        if pycountry.countries.get(alpha_2=code) is None:
            raise ValueError(
                f"'{value}' is not a valid ISO 3166-1 alpha-2 country code."
            )
        return code

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if len(value) > MAX_DESCRIPTION_LENGTH:
            raise ValueError(
                f"Description must be at most {MAX_DESCRIPTION_LENGTH} characters "
                f"(got {len(value)})."
            )
        if _URL_PATTERN.search(value):
            raise ValueError("Description must not contain URLs.")
        if _PHONE_PATTERN.search(value):
            raise ValueError("Description must not contain phone numbers.")
        return value

    @field_validator("short_description")
    @classmethod
    def validate_short_description(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if len(value) > MAX_SHORT_DESCRIPTION_LENGTH:
            raise ValueError(
                f"Short description must be at most {MAX_SHORT_DESCRIPTION_LENGTH} "
                f"characters (got {len(value)})."
            )
        return value

    @field_validator("opening_date")
    @classmethod
    def validate_opening_date(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not _OPENING_DATE_FMT.match(value):
            raise ValueError(
                f"Opening date '{value}' must be in YYYY-MM-DD format."
            )
        # Ensure the date is actually real (e.g. not 2024-02-30).
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(
                f"Opening date '{value}' is not a valid calendar date."
            ) from exc
        return value

    @field_validator("regular_hours")
    @classmethod
    def validate_regular_hours(cls, value: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        if value is None:
            return value
        all_errors: list[str] = []
        for entry in value:
            all_errors.extend(_validate_hours_block(entry))
        if all_errors:
            raise ValueError(
                "Regular hours validation failed: " + "; ".join(all_errors)
            )
        return value

    @field_validator("special_hours")
    @classmethod
    def validate_special_hours(cls, value: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        if value is None:
            return value
        all_errors: list[str] = []
        for entry in value:
            all_errors.extend(_validate_hours_block(entry))
        if all_errors:
            raise ValueError(
                "Special hours validation failed: " + "; ".join(all_errors)
            )
        return value

    @field_validator("online_ordering_url", "appointment_url", "logo_url", "cover_photo_url")
    @classmethod
    def validate_optional_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not re.match(r"^https?://", value):
            raise ValueError("URL must start with http:// or https://.")
        try:
            HttpUrl(value)
        except Exception as exc:
            raise ValueError(f"Invalid URL: {exc}") from exc
        return value

    @field_validator("additional_photo_urls")
    @classmethod
    def validate_additional_photo_urls(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        for idx, url in enumerate(value):
            if not re.match(r"^https?://", url):
                raise ValueError(
                    f"additional_photo_urls[{idx}]: URL must start with http:// or https://."
                )
            try:
                HttpUrl(url)
            except Exception as exc:
                raise ValueError(
                    f"additional_photo_urls[{idx}]: Invalid URL: {exc}"
                ) from exc
        return value

    # -- Model-level validators (cross-field) --------------------------------

    @model_validator(mode="after")
    def validate_cross_field_rules(self) -> "GBPListing":
        """Validations that depend on multiple fields."""
        # secondary_categories: max 9, must not duplicate primary.
        if self.secondary_categories is not None:
            if len(self.secondary_categories) > MAX_SECONDARY_CATEGORIES:
                raise ValueError(
                    f"At most {MAX_SECONDARY_CATEGORIES} secondary categories allowed "
                    f"(got {len(self.secondary_categories)})."
                )
            primary_lower = self.primary_category.strip().lower()
            for cat in self.secondary_categories:
                if cat.strip().lower() == primary_lower:
                    raise ValueError(
                        f"Secondary category '{cat}' must not duplicate "
                        f"the primary category."
                    )

        # Postal code format per country.
        pattern = _POSTAL_CODE_PATTERNS.get(self.country_code)
        if pattern and not pattern.match(self.postal_code.strip()):
            raise ValueError(
                f"Postal code '{self.postal_code}' does not match the expected "
                f"format for country '{self.country_code}'."
            )

        return self


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def validate_record(record_dict: dict[str, Any]) -> ValidationResult:
    """Validate a single listing record dictionary.

    Runs the full Pydantic model validation and returns an aggregated
    :class:`ValidationResult`.
    """
    result = ValidationResult()

    try:
        listing = GBPListing(**record_dict)
    except ValidationError as exc:
        for error in exc.errors():
            field_name = ".".join(str(loc) for loc in error["loc"]) if error["loc"] else "unknown"
            message = f"{field_name}: {error['msg']}"
            result.add_error(field_name, message)
        return result

    # --- Soft / warning-level checks (not hard failures) -------------------

    # Warn if description is provided but very short.
    if listing.description is not None and len(listing.description) < 50:
        result.add_warning(
            "description",
            "Description is shorter than 50 characters; consider adding more detail.",
        )

    # Warn if no regular hours provided.
    if listing.regular_hours is None or len(listing.regular_hours) == 0:
        result.add_warning(
            "regular_hours",
            "No regular hours provided. Listings perform better with hours set.",
        )

    # Warn if website uses http instead of https.
    if listing.website.startswith("http://"):
        result.add_warning(
            "website",
            "Website uses HTTP. Consider upgrading to HTTPS.",
        )

    # Needs-review if opening_date is in the future.
    if listing.opening_date is not None:
        try:
            od = datetime.strptime(listing.opening_date, "%Y-%m-%d")
            if od.date() > datetime.now().date():
                result.mark_needs_review(
                    "opening_date",
                    f"Opening date ({listing.opening_date}) is in the future.",
                )
        except ValueError:
            pass  # Already caught by field validator.

    # Needs-review if service area business has a physical address.
    if listing.is_service_area_business and listing.address_line_1:
        result.mark_needs_review(
            "address_line_1",
            "Service-area businesses typically should not display a street address.",
        )

    return result


def validate_dataframe(df: pd.DataFrame) -> list[ValidationResult]:
    """Validate every row in *df* and return a list of :class:`ValidationResult`.

    Each row is converted to a dict (dropping NaN values) and run through
    :func:`validate_record`.
    """
    results: list[ValidationResult] = []
    for _, row in df.iterrows():
        # Drop NaN/None so optional fields remain unset rather than passed as
        # NaN which would confuse Pydantic.
        record = {
            k: v for k, v in row.to_dict().items() if pd.notna(v)
        }
        results.append(validate_record(record))
    return results


def get_validation_summary(results: list[ValidationResult]) -> dict[str, Any]:
    """Return an overview dict with counts per :class:`ValidationStatus`.

    Example return value::

        {
            "total": 150,
            "valid": 120,
            "warning": 15,
            "error": 10,
            "needs_review": 5,
            "error_rate": 0.0667,
            "top_errors": [("business_name: ...", 8), ...],
        }
    """
    counts: dict[str, int] = {s.value: 0 for s in ValidationStatus}
    error_freq: dict[str, int] = {}

    for res in results:
        counts[res.status.value] += 1
        for err in res.errors:
            error_freq[err] = error_freq.get(err, 0) + 1

    total = len(results)
    top_errors = sorted(error_freq.items(), key=lambda x: x[1], reverse=True)[:10]

    return {
        "total": total,
        **counts,
        "error_rate": round(counts["error"] / total, 4) if total else 0.0,
        "top_errors": top_errors,
    }
