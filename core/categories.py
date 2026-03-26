"""
Category taxonomy cache and fuzzy matching for Google Business Profile categories.

Provides a hardcoded taxonomy of common GBP categories, API-based fetching with
caching via Streamlit session state, and fuzzy search/validation utilities powered
by thefuzz.
"""

from __future__ import annotations

import logging
from typing import Optional

from thefuzz import fuzz, process

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Hardcoded GBP category taxonomy (100 common categories)
# ---------------------------------------------------------------------------

CATEGORY_TAXONOMY: list[str] = [
    # -- Ecommerce & retail --
    "E-commerce service",
    "Online retailer",
    "Delivery service",
    "Shipping service",
    "Wholesaler",
    "Warehouse",
    "Distribution service",
    "Freight forwarding service",
    "Fulfillment service",
    "Drop shipping service",
    "Clothing store",
    "Electronics store",
    "Furniture store",
    "Grocery store",
    "Pet store",
    "Book store",
    "Toy store",
    "Shoe store",
    "Jewelry store",
    "Sporting goods store",
    "Hardware store",
    "Home goods store",
    "Gift shop",
    "Bicycle shop",
    "Musical instrument store",
    "Office supply store",
    "Discount store",
    "Department store",
    "Shopping mall",
    "Convenience store",
    "Thrift store",
    "Outlet store",
    "Cosmetics store",
    "Mobile phone store",
    "Computer store",
    "Appliance store",
    "Mattress store",
    "Vitamin & supplements store",
    "Baby store",
    "Bridal shop",
    "Florist",
    "Liquor store",
    "Wine store",
    "Tobacco shop",
    # -- Food & drink --
    "Restaurant",
    "Cafe",
    "Coffee shop",
    "Bakery",
    "Bar",
    "Pizza restaurant",
    "Fast food restaurant",
    "Food truck",
    "Ice cream shop",
    "Juice bar",
    "Catering service",
    # -- Health & beauty --
    "Hair salon",
    "Barber shop",
    "Beauty salon",
    "Spa",
    "Nail salon",
    "Gym",
    "Yoga studio",
    "Dentist",
    "Doctor",
    "Pharmacy",
    "Optician",
    "Chiropractor",
    "Physical therapist",
    "Veterinarian",
    # -- Automotive --
    "Auto repair shop",
    "Car dealer",
    "Car wash",
    "Gas station",
    "Tire shop",
    "Auto parts store",
    # -- Professional services --
    "Accounting firm",
    "Law firm",
    "Insurance agency",
    "Real estate agency",
    "Marketing agency",
    "Web design company",
    "Software company",
    "Consulting firm",
    "Employment agency",
    "Printing service",
    "Photography studio",
    # -- Home services --
    "Plumber",
    "Electrician",
    "Locksmith",
    "Cleaning service",
    "Landscaping company",
    "Moving company",
    "Pest control service",
    "Roofing contractor",
    "HVAC contractor",
    "Painter",
    # -- Education & entertainment --
    "School",
    "Tutor",
    "Driving school",
    "Dance school",
    "Art gallery",
    "Museum",
    "Movie theater",
    "Amusement park",
    # -- Travel & accommodation --
    "Hotel",
    "Hostel",
    "Bed & breakfast",
    "Travel agency",
    # -- Finance --
    "Bank",
    "ATM",
    "Accountant",
    "Financial planner",
]

# ---------------------------------------------------------------------------
# Curated ecommerce-relevant subset for quick suggestions
# ---------------------------------------------------------------------------

ECOMMERCE_CATEGORIES: list[str] = [
    "E-commerce service",
    "Online retailer",
    "Delivery service",
    "Shipping service",
    "Wholesaler",
    "Warehouse",
    "Distribution service",
    "Freight forwarding service",
    "Fulfillment service",
    "Drop shipping service",
    "Clothing store",
    "Electronics store",
    "Furniture store",
    "Grocery store",
    "Pet store",
    "Book store",
    "Toy store",
    "Shoe store",
    "Jewelry store",
    "Sporting goods store",
    "Home goods store",
    "Gift shop",
    "Cosmetics store",
    "Mobile phone store",
    "Computer store",
    "Appliance store",
    "Office supply store",
    "Discount store",
    "Department store",
    "Outlet store",
    "Convenience store",
    "Thrift store",
    "Vitamin & supplements store",
    "Baby store",
]


# ---------------------------------------------------------------------------
# API fetching with Streamlit session-state cache
# ---------------------------------------------------------------------------


def fetch_categories_from_api(
    credentials,
    region_code: str = "US",
    language_code: str = "en",
) -> list[str]:
    """Fetch the full GBP category taxonomy from the Google API.

    Results are cached in ``st.session_state`` under the key
    ``gbp_categories_{region_code}_{language_code}`` so that repeated calls
    within the same Streamlit session avoid redundant network requests.

    Parameters
    ----------
    credentials:
        An authorized Google OAuth2 credentials object.
    region_code:
        ISO 3166-1 alpha-2 region code (default ``"US"``).
    language_code:
        BCP-47 language code (default ``"en"``).

    Returns
    -------
    list[str]
        A list of category display names.  Falls back to
        :data:`CATEGORY_TAXONOMY` when the API call fails.
    """
    try:
        import streamlit as st
    except ImportError:
        st = None  # type: ignore[assignment]

    cache_key = f"gbp_categories_{region_code}_{language_code}"

    # Return cached result when available.
    if st is not None and cache_key in st.session_state:
        return st.session_state[cache_key]

    try:
        from googleapiclient.discovery import build

        service = build(
            "mybusinessbusinessinformation",
            "v1",
            credentials=credentials,
        )

        categories: list[str] = []
        page_token: Optional[str] = None

        while True:
            request = service.categories().list(
                regionCode=region_code,
                languageCode=language_code,
                pageSize=100,
                pageToken=page_token,
            )
            response = request.execute()

            for cat in response.get("categories", []):
                display_name = cat.get("displayName")
                if display_name:
                    categories.append(display_name)

            page_token = response.get("nextPageToken")
            if not page_token:
                break

        if categories:
            if st is not None:
                st.session_state[cache_key] = categories
            logger.info(
                "Fetched %d categories from API for region=%s lang=%s",
                len(categories),
                region_code,
                language_code,
            )
            return categories

        # API returned an empty list -- fall through to hardcoded.
        logger.warning(
            "API returned no categories for region=%s lang=%s; using hardcoded list.",
            region_code,
            language_code,
        )

    except Exception:
        logger.warning(
            "Failed to fetch categories from API; falling back to hardcoded list.",
            exc_info=True,
        )

    # Fallback: cache the hardcoded list so subsequent calls are instant.
    if st is not None:
        st.session_state[cache_key] = list(CATEGORY_TAXONOMY)
    return list(CATEGORY_TAXONOMY)


# ---------------------------------------------------------------------------
# Fuzzy search / validation helpers
# ---------------------------------------------------------------------------


def _resolve_categories(categories_list: Optional[list[str]]) -> list[str]:
    """Return *categories_list* if provided, otherwise :data:`CATEGORY_TAXONOMY`."""
    if categories_list is not None:
        return categories_list
    return CATEGORY_TAXONOMY


def search_categories(
    query: str,
    categories_list: Optional[list[str]] = None,
    limit: int = 10,
) -> list[tuple[str, int]]:
    """Fuzzy-search categories matching *query*.

    Parameters
    ----------
    query:
        The search string (case-insensitive).
    categories_list:
        Categories to search within.  Defaults to :data:`CATEGORY_TAXONOMY`.
    limit:
        Maximum number of results to return.

    Returns
    -------
    list[tuple[str, int]]
        A list of ``(category_name, score)`` tuples sorted by descending
        score.  Scores range from 0 to 100.
    """
    categories = _resolve_categories(categories_list)

    if not query or not query.strip():
        return []

    if not categories:
        return []

    results = process.extract(
        query,
        categories,
        scorer=fuzz.WRatio,
        limit=limit,
    )

    # process.extract returns list of (match, score) or (match, score, index).
    # Normalize to (match, score).
    return [(match, score) for match, score, *_ in results]


def validate_category(
    category_name: str,
    categories_list: Optional[list[str]] = None,
) -> bool:
    """Check whether *category_name* is an exact (case-insensitive) match.

    Parameters
    ----------
    category_name:
        The category name to validate.
    categories_list:
        Categories to check against.  Defaults to :data:`CATEGORY_TAXONOMY`.

    Returns
    -------
    bool
        ``True`` if an exact case-insensitive match exists.
    """
    categories = _resolve_categories(categories_list)
    normalized = category_name.strip().lower()
    return any(c.lower() == normalized for c in categories)


def suggest_categories(
    category_name: str,
    categories_list: Optional[list[str]] = None,
    limit: int = 5,
) -> list[str]:
    """Suggest the closest matching categories for a non-matching name.

    This is a convenience wrapper around :func:`search_categories` that
    returns only the category names (no scores).

    Parameters
    ----------
    category_name:
        The (possibly misspelled or non-standard) category name.
    categories_list:
        Categories to search within.  Defaults to :data:`CATEGORY_TAXONOMY`.
    limit:
        Maximum number of suggestions.

    Returns
    -------
    list[str]
        Up to *limit* category names sorted by relevance.
    """
    matches = search_categories(
        query=category_name,
        categories_list=categories_list,
        limit=limit,
    )
    return [name for name, _score in matches]
