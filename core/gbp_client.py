"""Google Business Profile API v1 client wrapper.

Provides a high-level interface to the GBP (formerly GMB) API with
built-in rate limiting, exponential backoff, batch operations, and
automatic create-vs-update resolution.
"""

import logging
import time
from typing import Any, Optional

import requests as http_requests
from googleapiclient import errors as api_errors
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_REQUESTS_PER_MINUTE = 60
_MIN_INTERVAL = 60.0 / _REQUESTS_PER_MINUTE  # ~1 second between calls
_BATCH_SIZE = 20
_MAX_RETRIES = 5
_INITIAL_BACKOFF = 1.0  # seconds
_BACKOFF_MULTIPLIER = 2.0

# GBP API service parameters
_API_SERVICE_NAME = "mybusinessbusinessinformation"
_API_VERSION = "v1"
_ACCOUNT_MANAGEMENT_SERVICE = "mybusinessaccountmanagement"
_ACCOUNT_MANAGEMENT_VERSION = "v1"


class GBPClientError(Exception):
    """Base exception for GBP client errors."""


class GBPRateLimitError(GBPClientError):
    """Raised when rate limit is exhausted and retries are exceeded."""


class GBPNotFoundError(GBPClientError):
    """Raised when a requested resource is not found."""


class GBPClient:
    """Wrapper around the Google Business Profile API v1.

    Handles authentication, rate limiting, exponential backoff on 429
    responses, batch operations (groups of up to 20), and automatic
    create-vs-update resolution.

    Args:
        credentials: An ``google.oauth2.credentials.Credentials`` (or
            compatible) object authorised for the GBP scopes.
    """

    def __init__(self, credentials: Any) -> None:
        self._credentials = credentials
        self._last_request_time: float = 0.0

        try:
            self._biz_service = build(
                _API_SERVICE_NAME,
                _API_VERSION,
                credentials=credentials,
                cache_discovery=False,
            )
            self._account_service = build(
                _ACCOUNT_MANAGEMENT_SERVICE,
                _ACCOUNT_MANAGEMENT_VERSION,
                credentials=credentials,
                cache_discovery=False,
            )
        except Exception as exc:
            raise GBPClientError(
                f"Failed to build GBP API services: {exc}"
            ) from exc

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _throttle(self) -> None:
        """Enforce the per-minute rate limit by sleeping if necessary."""
        now = time.monotonic()
        elapsed = now - self._last_request_time
        if elapsed < _MIN_INTERVAL:
            time.sleep(_MIN_INTERVAL - elapsed)
        self._last_request_time = time.monotonic()

    def _execute_with_backoff(self, request: Any) -> Any:
        """Execute an API request with rate-limit throttling and
        exponential backoff on HTTP 429 responses.

        Returns the parsed response body.

        Raises:
            GBPRateLimitError: if retries are exhausted on 429.
            GBPClientError: on any other API error.
        """
        backoff = _INITIAL_BACKOFF
        for attempt in range(1, _MAX_RETRIES + 1):
            self._throttle()
            try:
                return request.execute()
            except api_errors.HttpError as exc:
                status = exc.resp.status if exc.resp else None
                if status == 429:
                    if attempt == _MAX_RETRIES:
                        raise GBPRateLimitError(
                            f"Rate limit exceeded after {_MAX_RETRIES} retries"
                        ) from exc
                    logger.warning(
                        "Rate limited (429) on attempt %d/%d. "
                        "Backing off %.1fs.",
                        attempt,
                        _MAX_RETRIES,
                        backoff,
                    )
                    time.sleep(backoff)
                    backoff *= _BACKOFF_MULTIPLIER
                elif status == 404:
                    raise GBPNotFoundError(str(exc)) from exc
                else:
                    raise GBPClientError(
                        f"GBP API error (HTTP {status}): {exc}"
                    ) from exc
        # Unreachable, but keeps type-checkers happy.
        raise GBPRateLimitError("Retries exhausted")  # pragma: no cover

    @staticmethod
    def _paginate(initial_request, list_method, items_key: str) -> list[dict]:
        """Exhaust a paginated list endpoint, collecting all items."""
        # We cannot call _execute_with_backoff on paginated helpers directly,
        # so this is handled via the public methods that use it.
        raise NotImplementedError  # pragma: no cover – not called directly

    # ------------------------------------------------------------------
    # Account management
    # ------------------------------------------------------------------

    def list_accounts(self) -> list[dict]:
        """Return all accounts accessible by the authenticated user.

        Returns:
            A list of account resource dicts, each containing at least
            ``name``, ``accountName``, and ``type``.
        """
        accounts: list[dict] = []
        request = self._account_service.accounts().list()
        while request is not None:
            response = self._execute_with_backoff(request)
            accounts.extend(response.get("accounts", []))
            next_page = response.get("nextPageToken")
            if next_page:
                request = self._account_service.accounts().list(
                    pageToken=next_page
                )
            else:
                request = None
        return accounts

    # ------------------------------------------------------------------
    # Location CRUD
    # ------------------------------------------------------------------

    def list_locations(self, account_name: str) -> list[dict]:
        """List all locations under *account_name*.

        Args:
            account_name: Resource name, e.g. ``accounts/123456``.

        Returns:
            List of location resource dicts.
        """
        locations: list[dict] = []
        request = self._biz_service.accounts().locations().list(
            parent=account_name,
            readMask="name,title,storefrontAddress,phoneNumbers,"
                     "categories,websiteUri,storeCode,regularHours,"
                     "metadata,profile,labels",
        )
        while request is not None:
            response = self._execute_with_backoff(request)
            locations.extend(response.get("locations", []))
            next_page = response.get("nextPageToken")
            if next_page:
                request = (
                    self._biz_service.accounts().locations().list(
                        parent=account_name,
                        pageToken=next_page,
                        readMask="name,title,storefrontAddress,phoneNumbers,"
                                 "categories,websiteUri,storeCode,regularHours,"
                                 "metadata,profile,labels",
                    )
                )
            else:
                request = None
        return locations

    def create_location(
        self, account_name: str, location_data: dict
    ) -> dict:
        """Create a new location under *account_name*.

        Args:
            account_name: Parent account resource name.
            location_data: Location body in GBP API format.

        Returns:
            The created location resource dict.
        """
        request = (
            self._biz_service.accounts().locations().create(
                parent=account_name,
                body=location_data,
            )
        )
        result = self._execute_with_backoff(request)
        logger.info(
            "Created location %s under %s",
            result.get("name", "?"),
            account_name,
        )
        return result

    def update_location(
        self,
        location_name: str,
        location_data: dict,
        update_mask: str,
    ) -> dict:
        """Patch an existing location.

        Args:
            location_name: Full resource name, e.g.
                ``locations/123456789``.
            location_data: Fields to update (GBP API format).
            update_mask: Comma-separated field mask, e.g.
                ``title,storefrontAddress,phoneNumbers``.

        Returns:
            The updated location resource dict.
        """
        request = self._biz_service.accounts().locations().patch(
            name=location_name,
            body=location_data,
            updateMask=update_mask,
        )
        result = self._execute_with_backoff(request)
        logger.info("Updated location %s (mask=%s)", location_name, update_mask)
        return result

    # ------------------------------------------------------------------
    # Search / match
    # ------------------------------------------------------------------

    def search_location(
        self,
        account_name: str,
        *,
        store_code: Optional[str] = None,
        title: Optional[str] = None,
        address: Optional[dict] = None,
    ) -> Optional[dict]:
        """Find an existing location by store code, or by title + address.

        The method fetches all locations for the account and performs a
        local match (the GBP API does not expose a server-side search for
        arbitrary fields).

        Args:
            account_name: Parent account resource name.
            store_code: Optional store code to match exactly.
            title: Optional business title to match (case-insensitive).
            address: Optional address dict with keys ``addressLines``,
                ``locality``, ``administrativeArea``, ``postalCode``, and
                ``regionCode`` for matching.

        Returns:
            The first matching location dict, or ``None``.
        """
        locations = self.list_locations(account_name)

        # 1. Try exact store_code match first.
        if store_code:
            for loc in locations:
                if loc.get("storeCode") == store_code:
                    logger.debug(
                        "Matched location %s by storeCode=%s",
                        loc.get("name"),
                        store_code,
                    )
                    return loc

        # 2. Fall back to title + address match.
        if title and address:
            target_title = title.strip().lower()
            target_postal = (address.get("postalCode") or "").strip()
            target_lines = [
                line.strip().lower()
                for line in (address.get("addressLines") or [])
            ]
            for loc in locations:
                loc_title = (loc.get("title") or "").strip().lower()
                loc_addr = loc.get("storefrontAddress") or {}
                loc_postal = (loc_addr.get("postalCode") or "").strip()
                loc_lines = [
                    line.strip().lower()
                    for line in (loc_addr.get("addressLines") or [])
                ]
                if (
                    loc_title == target_title
                    and loc_postal == target_postal
                    and loc_lines == target_lines
                ):
                    logger.debug(
                        "Matched location %s by title+address",
                        loc.get("name"),
                    )
                    return loc

        return None

    # ------------------------------------------------------------------
    # Batch operations
    # ------------------------------------------------------------------

    def batch_create_locations(
        self,
        account_name: str,
        locations_data: list[dict],
    ) -> list[dict]:
        """Create locations in batches of up to 20 with rate limiting.

        Args:
            account_name: Parent account resource name.
            locations_data: List of location body dicts in GBP API format.

        Returns:
            List of created location resource dicts (order matches input).
        """
        results: list[dict] = []
        total = len(locations_data)
        for offset in range(0, total, _BATCH_SIZE):
            chunk = locations_data[offset : offset + _BATCH_SIZE]
            chunk_num = (offset // _BATCH_SIZE) + 1
            total_chunks = (total + _BATCH_SIZE - 1) // _BATCH_SIZE
            logger.info(
                "Batch create chunk %d/%d (%d locations)",
                chunk_num,
                total_chunks,
                len(chunk),
            )
            for loc_data in chunk:
                try:
                    created = self.create_location(account_name, loc_data)
                    results.append(created)
                except GBPClientError as exc:
                    logger.error(
                        "Failed to create location (storeCode=%s): %s",
                        loc_data.get("storeCode", "N/A"),
                        exc,
                    )
                    results.append({"error": str(exc), "input": loc_data})
        return results

    def batch_update_locations(
        self,
        locations_updates: list[dict],
    ) -> list[dict]:
        """Update locations in batches of up to 20 with rate limiting.

        Args:
            locations_updates: List of dicts, each with keys:
                - ``location_name`` (str): resource name to update.
                - ``location_data`` (dict): fields to patch.
                - ``update_mask`` (str): comma-separated field mask.

        Returns:
            List of updated location resource dicts (order matches input).
        """
        results: list[dict] = []
        total = len(locations_updates)
        for offset in range(0, total, _BATCH_SIZE):
            chunk = locations_updates[offset : offset + _BATCH_SIZE]
            chunk_num = (offset // _BATCH_SIZE) + 1
            total_chunks = (total + _BATCH_SIZE - 1) // _BATCH_SIZE
            logger.info(
                "Batch update chunk %d/%d (%d locations)",
                chunk_num,
                total_chunks,
                len(chunk),
            )
            for entry in chunk:
                try:
                    updated = self.update_location(
                        location_name=entry["location_name"],
                        location_data=entry["location_data"],
                        update_mask=entry["update_mask"],
                    )
                    results.append(updated)
                except GBPClientError as exc:
                    logger.error(
                        "Failed to update location %s: %s",
                        entry.get("location_name", "?"),
                        exc,
                    )
                    results.append({"error": str(exc), "input": entry})
        return results

    # ------------------------------------------------------------------
    # Categories taxonomy
    # ------------------------------------------------------------------

    def get_categories(
        self,
        region_code: str = "us",
        language_code: str = "en",
    ) -> list[dict]:
        """Fetch the full GBP category taxonomy.

        Args:
            region_code: ISO 3166-1 alpha-2 country code.
            language_code: BCP-47 language code.

        Returns:
            List of category dicts with ``name`` and ``displayName``.
        """
        categories: list[dict] = []
        request = self._biz_service.categories().list(
            regionCode=region_code,
            languageCode=language_code,
            view="FULL",
        )
        while request is not None:
            response = self._execute_with_backoff(request)
            categories.extend(response.get("categories", []))
            next_page = response.get("nextPageToken")
            if next_page:
                request = self._biz_service.categories().list(
                    regionCode=region_code,
                    languageCode=language_code,
                    view="FULL",
                    pageToken=next_page,
                )
            else:
                request = None
        logger.info("Fetched %d categories for %s/%s", len(categories), region_code, language_code)
        return categories

    # ------------------------------------------------------------------
    # Media
    # ------------------------------------------------------------------

    def upload_media(
        self,
        location_name: str,
        media_url: str,
        category: str = "PHOTO",
    ) -> dict:
        """Upload a photo or media item to a location.

        The GBP media API accepts a ``sourceUrl`` (publicly reachable URL)
        rather than requiring a binary upload.

        Args:
            location_name: Location resource name.
            media_url: Public URL of the image to attach.
            category: Media category, one of ``PHOTO``, ``LOGO``,
                ``COVER``, ``EXTERIOR``, ``INTERIOR``, ``PRODUCT``,
                ``AT_WORK``, ``FOOD_AND_DRINK``, ``MENU``, ``COMMON_AREA``,
                ``ROOMS``, ``TEAMS``, ``ADDITIONAL``.

        Returns:
            The created media item resource dict.

        Raises:
            GBPClientError: if the URL is unreachable or the API rejects
                the request.
        """
        # Validate URL is reachable before calling the API.
        try:
            head_resp = http_requests.head(media_url, timeout=10, allow_redirects=True)
            head_resp.raise_for_status()
        except http_requests.RequestException as exc:
            raise GBPClientError(
                f"Media URL is not reachable ({media_url}): {exc}"
            ) from exc

        media_body = {
            "mediaFormat": "PHOTO",
            "locationAssociation": {"category": category},
            "sourceUrl": media_url,
        }

        # The media endpoint lives under a separate service discovery.
        # We build it lazily and cache.
        media_service = self._get_media_service()

        request = media_service.accounts().locations().media().create(
            parent=location_name,
            body=media_body,
        )
        result = self._execute_with_backoff(request)
        logger.info(
            "Uploaded media (%s) to %s from %s",
            category,
            location_name,
            media_url,
        )
        return result

    def _get_media_service(self) -> Any:
        """Lazily build and cache the media management API service."""
        if not hasattr(self, "_media_service"):
            try:
                self._media_service = build(
                    "mybusiness",
                    "v4",
                    credentials=self._credentials,
                    cache_discovery=False,
                )
            except Exception as exc:
                raise GBPClientError(
                    f"Failed to build GBP media service: {exc}"
                ) from exc
        return self._media_service

    # ------------------------------------------------------------------
    # Place action links
    # ------------------------------------------------------------------

    def create_place_action_link(
        self,
        location_name: str,
        link_type: str,
        uri: str,
    ) -> dict:
        """Add a place action link (e.g. order, appointment) to a location.

        Args:
            location_name: Location resource name.
            link_type: Action type, e.g. ``ORDER``, ``APPOINTMENT``,
                ``ONLINE_ORDER``, ``FOOD_ORDERING``,
                ``FOOD_DELIVERY``, ``FOOD_TAKEOUT``, ``SHOP_ONLINE``.
            uri: Target URL for the action.

        Returns:
            The created placeActionLink resource dict.
        """
        body = {
            "placeActionType": link_type,
            "uri": uri,
        }
        # Place action links use the v1 placeActionLinks endpoint.
        request = (
            self._biz_service.locations()
            .placeActionLinks()
            .create(parent=location_name, body=body)
        )
        result = self._execute_with_backoff(request)
        logger.info(
            "Created place action link (%s) for %s -> %s",
            link_type,
            location_name,
            uri,
        )
        return result

    # ------------------------------------------------------------------
    # Format conversion helpers
    # ------------------------------------------------------------------

    @staticmethod
    def build_location_body(internal_data: dict) -> dict:
        """Convert an internal-format location dict to the GBP API location
        resource body.

        Expected keys in *internal_data* (all optional unless noted):

        - ``store_code`` (str)
        - ``business_name`` (str, required)
        - ``address_line_1`` (str)
        - ``address_line_2`` (str)
        - ``city`` (str)
        - ``state`` (str)
        - ``zip_code`` (str)
        - ``country_code`` (str, ISO 3166-1 alpha-2, default ``US``)
        - ``primary_phone`` (str)
        - ``additional_phones`` (list[str])
        - ``primary_category_id`` (str, GBP category resource name)
        - ``additional_category_ids`` (list[str])
        - ``website_url`` (str)
        - ``description`` (str)
        - ``opening_date`` (str, ISO date ``YYYY-MM-DD``)
        - ``labels`` (list[str])
        - ``regular_hours`` (dict mapping day name to list of
          ``{"open": "HH:MM", "close": "HH:MM"}`` periods)

        Returns:
            A dict suitable for passing to ``create_location`` or
            ``update_location``.
        """
        body: dict[str, Any] = {}

        # Title
        if "business_name" in internal_data:
            body["title"] = internal_data["business_name"]

        # Store code
        if "store_code" in internal_data:
            body["storeCode"] = internal_data["store_code"]

        # Address
        address_lines = []
        if internal_data.get("address_line_1"):
            address_lines.append(internal_data["address_line_1"])
        if internal_data.get("address_line_2"):
            address_lines.append(internal_data["address_line_2"])

        if address_lines or internal_data.get("city"):
            body["storefrontAddress"] = {
                "addressLines": address_lines,
                "locality": internal_data.get("city", ""),
                "administrativeArea": internal_data.get("state", ""),
                "postalCode": internal_data.get("zip_code", ""),
                "regionCode": internal_data.get("country_code", "US"),
            }

        # Phone numbers
        phones: dict[str, Any] = {}
        if internal_data.get("primary_phone"):
            phones["primaryPhone"] = internal_data["primary_phone"]
        additional = internal_data.get("additional_phones")
        if additional:
            phones["additionalPhones"] = list(additional)
        if phones:
            body["phoneNumbers"] = phones

        # Categories
        if internal_data.get("primary_category_id"):
            categories: dict[str, Any] = {
                "primaryCategory": {
                    "name": internal_data["primary_category_id"],
                },
            }
            additional_cats = internal_data.get("additional_category_ids")
            if additional_cats:
                categories["additionalCategories"] = [
                    {"name": cat_id} for cat_id in additional_cats
                ]
            body["categories"] = categories

        # Website
        if internal_data.get("website_url"):
            body["websiteUri"] = internal_data["website_url"]

        # Description / profile
        if internal_data.get("description"):
            body["profile"] = {"description": internal_data["description"]}

        # Opening date
        if internal_data.get("opening_date"):
            parts = internal_data["opening_date"].split("-")
            if len(parts) == 3:
                body["openInfo"] = {
                    "openingDate": {
                        "year": int(parts[0]),
                        "month": int(parts[1]),
                        "day": int(parts[2]),
                    },
                    "status": "OPEN",
                }

        # Labels
        if internal_data.get("labels"):
            body["labels"] = list(internal_data["labels"])

        # Regular hours
        raw_hours = internal_data.get("regular_hours")
        if raw_hours:
            _DAY_MAP = {
                "monday": "MONDAY",
                "tuesday": "TUESDAY",
                "wednesday": "WEDNESDAY",
                "thursday": "THURSDAY",
                "friday": "FRIDAY",
                "saturday": "SATURDAY",
                "sunday": "SUNDAY",
            }
            periods: list[dict] = []
            for day_name, slots in raw_hours.items():
                api_day = _DAY_MAP.get(day_name.lower(), day_name.upper())
                for slot in slots:
                    open_parts = slot["open"].split(":")
                    close_parts = slot["close"].split(":")
                    periods.append(
                        {
                            "openDay": api_day,
                            "openTime": {
                                "hours": int(open_parts[0]),
                                "minutes": int(open_parts[1]) if len(open_parts) > 1 else 0,
                            },
                            "closeDay": api_day,
                            "closeTime": {
                                "hours": int(close_parts[0]),
                                "minutes": int(close_parts[1]) if len(close_parts) > 1 else 0,
                            },
                        }
                    )
            if periods:
                body["regularHours"] = {"periods": periods}

        return body

    @staticmethod
    def build_update_mask(location_data: dict) -> str:
        """Derive a comma-separated update mask from the keys present in
        a GBP API location body dict.

        Args:
            location_data: A location body dict (GBP API format).

        Returns:
            A string like ``"title,storefrontAddress,phoneNumbers"``.
        """
        return ",".join(sorted(location_data.keys()))

    # ------------------------------------------------------------------
    # High-level create-or-update
    # ------------------------------------------------------------------

    def upsert_location(
        self,
        account_name: str,
        internal_data: dict,
    ) -> dict:
        """Create or update a single location using internal-format data.

        Resolution order:
        1. If ``store_code`` is present, search by store code.
        2. Otherwise, search by ``business_name`` + address.
        3. If found, patch the existing location.
        4. If not found, create a new one.

        Args:
            account_name: Parent account resource name.
            internal_data: Location data in the internal format accepted
                by :meth:`build_location_body`.

        Returns:
            The created or updated location resource dict.
        """
        location_body = self.build_location_body(internal_data)

        # Try to find existing location.
        existing = self.search_location(
            account_name,
            store_code=internal_data.get("store_code"),
            title=internal_data.get("business_name"),
            address=location_body.get("storefrontAddress"),
        )

        if existing:
            location_name = existing["name"]
            update_mask = self.build_update_mask(location_body)
            logger.info(
                "Location found (%s) - updating with mask: %s",
                location_name,
                update_mask,
            )
            return self.update_location(location_name, location_body, update_mask)

        logger.info(
            "No existing location found for '%s' - creating new.",
            internal_data.get("business_name", "?"),
        )
        return self.create_location(account_name, location_body)

    def batch_upsert_locations(
        self,
        account_name: str,
        internal_data_list: list[dict],
    ) -> list[dict]:
        """Batch create-or-update locations.

        For each entry the method resolves whether to create or update,
        then executes the appropriate operation with rate limiting in
        batches of up to 20.

        Args:
            account_name: Parent account resource name.
            internal_data_list: List of location dicts in internal format.

        Returns:
            List of result dicts (created/updated locations or error
            entries), order matching the input.
        """
        results: list[dict] = []
        total = len(internal_data_list)
        for offset in range(0, total, _BATCH_SIZE):
            chunk = internal_data_list[offset : offset + _BATCH_SIZE]
            chunk_num = (offset // _BATCH_SIZE) + 1
            total_chunks = (total + _BATCH_SIZE - 1) // _BATCH_SIZE
            logger.info(
                "Batch upsert chunk %d/%d (%d locations)",
                chunk_num,
                total_chunks,
                len(chunk),
            )
            for entry in chunk:
                try:
                    result = self.upsert_location(account_name, entry)
                    results.append(result)
                except GBPClientError as exc:
                    logger.error(
                        "Failed to upsert location (store_code=%s): %s",
                        entry.get("store_code", "N/A"),
                        exc,
                    )
                    results.append({"error": str(exc), "input": entry})
        return results
