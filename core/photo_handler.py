"""
Photo URL validation and upload logic for Google Business Profile.

Validates photo URLs against GBP requirements (dimensions, file size, format)
and provides upload functionality via the GBP API. Supports LOGO, COVER,
PRODUCT, and ADDITIONAL photo categories.
"""

from __future__ import annotations

import io
import logging
from typing import Any

import requests
from PIL import Image

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Photo requirement constants
# ---------------------------------------------------------------------------

MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB

ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png"}
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png"}

# Per-category dimension requirements: (min_width, min_height, rec_width, rec_height)
PHOTO_REQUIREMENTS: dict[str, dict[str, Any]] = {
    "LOGO": {
        "min_width": 250,
        "min_height": 250,
        "recommended_width": 720,
        "recommended_height": 720,
        "max_file_size": MAX_FILE_SIZE_BYTES,
    },
    "COVER": {
        "min_width": 480,
        "min_height": 270,
        "recommended_width": 1080,
        "recommended_height": 608,
        "max_file_size": MAX_FILE_SIZE_BYTES,
    },
    "PRODUCT": {
        "min_width": 250,
        "min_height": 250,
        "recommended_width": 720,
        "recommended_height": 720,
        "max_file_size": MAX_FILE_SIZE_BYTES,
    },
    "ADDITIONAL": {
        "min_width": 250,
        "min_height": 250,
        "recommended_width": 720,
        "recommended_height": 720,
        "max_file_size": MAX_FILE_SIZE_BYTES,
    },
}

_REQUEST_TIMEOUT_SECONDS = 15
_DOWNLOAD_TIMEOUT_SECONDS = 30


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_requirements(photo_type: str) -> dict[str, Any]:
    """Return the requirement dict for a photo type, defaulting to ADDITIONAL."""
    return PHOTO_REQUIREMENTS.get(photo_type.upper(), PHOTO_REQUIREMENTS["ADDITIONAL"])


def _head_request(url: str) -> requests.Response:
    """Send a HEAD request, falling back to a range-limited GET if HEAD is blocked."""
    try:
        resp = requests.head(url, timeout=_REQUEST_TIMEOUT_SECONDS, allow_redirects=True)
        # Some servers return 405 for HEAD; fall back to GET with a minimal range.
        if resp.status_code == 405:
            resp = requests.get(
                url,
                timeout=_REQUEST_TIMEOUT_SECONDS,
                allow_redirects=True,
                headers={"Range": "bytes=0-0"},
                stream=True,
            )
        return resp
    except requests.RequestException:
        raise


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def check_photo_dimensions(url: str, photo_type: str = "ADDITIONAL") -> dict:
    """Download an image into memory and verify its dimensions.

    Args:
        url: Publicly-reachable image URL.
        photo_type: One of LOGO, COVER, PRODUCT, ADDITIONAL.

    Returns:
        A dict with keys ``passed`` (bool), ``width``, ``height``,
        ``errors`` (list[str]), and ``warnings`` (list[str]).
    """
    reqs = _get_requirements(photo_type)
    result: dict[str, Any] = {
        "passed": True,
        "width": None,
        "height": None,
        "errors": [],
        "warnings": [],
    }

    try:
        resp = requests.get(url, timeout=_DOWNLOAD_TIMEOUT_SECONDS, stream=True)
        resp.raise_for_status()

        # Guard against unexpectedly large payloads.
        content_length = resp.headers.get("Content-Length")
        if content_length and int(content_length) > MAX_FILE_SIZE_BYTES:
            result["passed"] = False
            result["errors"].append(
                f"Image too large to download for dimension check "
                f"({int(content_length)} bytes exceeds {MAX_FILE_SIZE_BYTES} byte limit)."
            )
            return result

        # Read into memory with a hard cap.
        data = b""
        for chunk in resp.iter_content(chunk_size=64 * 1024):
            data += chunk
            if len(data) > MAX_FILE_SIZE_BYTES:
                result["passed"] = False
                result["errors"].append(
                    f"Image download exceeded {MAX_FILE_SIZE_BYTES} byte limit."
                )
                return result

        img = Image.open(io.BytesIO(data))
        width, height = img.size
        result["width"] = width
        result["height"] = height

        min_w = reqs["min_width"]
        min_h = reqs["min_height"]
        rec_w = reqs["recommended_width"]
        rec_h = reqs["recommended_height"]

        if width < min_w or height < min_h:
            result["passed"] = False
            result["errors"].append(
                f"Image dimensions {width}x{height} are below the minimum "
                f"{min_w}x{min_h} for {photo_type}."
            )
        elif width < rec_w or height < rec_h:
            result["warnings"].append(
                f"Image dimensions {width}x{height} are below the recommended "
                f"{rec_w}x{rec_h} for {photo_type}."
            )

    except requests.RequestException as exc:
        result["passed"] = False
        result["errors"].append(f"Failed to download image for dimension check: {exc}")
    except (OSError, SyntaxError) as exc:
        # Pillow raises OSError / SyntaxError for corrupt or unrecognisable images.
        result["passed"] = False
        result["errors"].append(f"Could not decode image: {exc}")

    return result


def validate_photo_url(
    url: str,
    photo_type: str = "ADDITIONAL",
) -> dict:
    """Validate a single photo URL against GBP requirements.

    Performs reachability, content-type, file-size, and (optionally) dimension
    checks.

    Args:
        url: The publicly-reachable URL of the photo.
        photo_type: Photo category -- LOGO, COVER, PRODUCT, or ADDITIONAL.

    Returns:
        A dict::

            {
                "valid": bool,
                "errors": list[str],
                "warnings": list[str],
                "dimensions": (width, height) | None,
                "size_bytes": int | None,
            }
    """
    result: dict[str, Any] = {
        "valid": True,
        "errors": [],
        "warnings": [],
        "dimensions": None,
        "size_bytes": None,
    }

    reqs = _get_requirements(photo_type)

    # ------------------------------------------------------------------
    # 1. Reachability & header checks via HEAD request
    # ------------------------------------------------------------------
    try:
        head_resp = _head_request(url)
    except requests.RequestException as exc:
        result["valid"] = False
        result["errors"].append(f"URL is not reachable: {exc}")
        return result

    if head_resp.status_code >= 400:
        result["valid"] = False
        result["errors"].append(
            f"URL returned HTTP {head_resp.status_code}."
        )
        return result

    # ------------------------------------------------------------------
    # 2. Content-type
    # ------------------------------------------------------------------
    content_type = head_resp.headers.get("Content-Type", "")
    # Normalise: strip parameters like charset
    mime = content_type.split(";")[0].strip().lower()

    if mime not in ALLOWED_CONTENT_TYPES:
        result["valid"] = False
        result["errors"].append(
            f"Unsupported content type '{mime}'. "
            f"Allowed types: {', '.join(sorted(ALLOWED_CONTENT_TYPES))}."
        )

    # ------------------------------------------------------------------
    # 3. File size (from Content-Length header)
    # ------------------------------------------------------------------
    content_length_str = head_resp.headers.get("Content-Length")
    if content_length_str:
        try:
            size_bytes = int(content_length_str)
            result["size_bytes"] = size_bytes
            if size_bytes > reqs["max_file_size"]:
                result["valid"] = False
                result["errors"].append(
                    f"File size {size_bytes:,} bytes exceeds the "
                    f"{reqs['max_file_size']:,} byte limit."
                )
        except ValueError:
            result["warnings"].append(
                "Could not parse Content-Length header; "
                "file size could not be verified from headers."
            )
    else:
        result["warnings"].append(
            "Server did not provide Content-Length; "
            "file size could not be verified from headers alone."
        )

    # ------------------------------------------------------------------
    # 4. Dimension check (requires downloading the image)
    # ------------------------------------------------------------------
    dim_result = check_photo_dimensions(url, photo_type)

    if dim_result["width"] is not None and dim_result["height"] is not None:
        result["dimensions"] = (dim_result["width"], dim_result["height"])

    result["errors"].extend(dim_result["errors"])
    result["warnings"].extend(dim_result["warnings"])

    # If the dimension download also gave us a real size but headers did not,
    # keep the header-derived size (already set) as the canonical value.

    if result["errors"]:
        result["valid"] = False

    return result


def validate_photo_urls_batch(
    urls_with_types: list[tuple[str, str]],
) -> list[dict]:
    """Validate multiple photo URLs.

    Args:
        urls_with_types: A list of ``(url, photo_type)`` tuples.

    Returns:
        A list of result dicts in the same order as the input, each matching
        the schema returned by :func:`validate_photo_url`.  An additional
        ``"url"`` key is included for convenience.
    """
    results: list[dict] = []
    for url, photo_type in urls_with_types:
        logger.info("Validating photo URL: %s (type=%s)", url, photo_type)
        single = validate_photo_url(url, photo_type)
        single["url"] = url
        single["photo_type"] = photo_type
        results.append(single)
    return results


def upload_photo_to_gbp(
    gbp_service: Any,
    location_name: str,
    photo_url: str,
    category: str,
    description: str = "",
) -> dict[str, Any]:
    """Upload a photo to a Google Business Profile location.

    Uses the ``mybusinessbusinessinformation`` API media endpoint to create a
    new media item from a publicly-accessible URL.

    Args:
        gbp_service: An authenticated ``googleapiclient.discovery.Resource``
            for the GBP API (e.g. ``mybusiness`` or media-capable service).
        location_name: The resource name of the location, e.g.
            ``"locations/123456789"``.
        photo_url: A publicly-reachable URL for the photo.
        category: The media category -- ``"LOGO"``, ``"COVER"``,
            ``"ADDITIONAL"``, ``"PRODUCT"``, etc.
        description: Optional description / caption for the photo.

    Returns:
        A dict with ``"success"`` (bool), and either ``"media_item"`` (the API
        response) or ``"error"`` (a human-readable message).
    """
    category_upper = category.upper()

    # Map friendly names to the API's MediaFormat enum.
    category_mapping = {
        "LOGO": "PROFILE",
        "COVER": "COVER",
        "ADDITIONAL": "ADDITIONAL",
        "PRODUCT": "PRODUCT",
    }
    api_category = category_mapping.get(category_upper, category_upper)

    media_item_body: dict[str, Any] = {
        "mediaFormat": "PHOTO",
        "locationAssociation": {
            "category": api_category,
        },
        "sourceUrl": photo_url,
    }

    if description:
        media_item_body["description"] = description

    try:
        # The GBP media endpoint lives under accounts/{account}/locations/{loc}/media.
        # The caller should provide ``location_name`` in the full resource form
        # accepted by the API (e.g. ``accounts/123/locations/456``).
        request = (
            gbp_service
            .accounts()
            .locations()
            .media()
            .create(parent=location_name, body=media_item_body)
        )
        response = request.execute()
        logger.info(
            "Successfully uploaded %s photo to %s.",
            category_upper,
            location_name,
        )
        return {"success": True, "media_item": response}

    except Exception as exc:
        logger.error(
            "Failed to upload %s photo to %s: %s",
            category_upper,
            location_name,
            exc,
        )
        return {"success": False, "error": str(exc)}
