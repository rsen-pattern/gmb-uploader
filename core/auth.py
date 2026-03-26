"""
OAuth2 authentication flow for Google Business Profile API.

Handles the full OAuth2 lifecycle: authorization URL generation, code exchange,
token refresh, and authenticated service construction. Designed for Streamlit
Cloud with secrets-based configuration and session_state token storage.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import streamlit as st
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/business.manage",
    "https://www.googleapis.com/auth/plus.business.manage",
]

_SESSION_KEY_CREDENTIALS = "google_oauth_credentials"
_SESSION_KEY_ACCOUNTS = "gbp_accounts"

# Google Business Profile API discovery details
_GBP_API_SERVICE = "mybusinessaccountmanagement"
_GBP_API_VERSION = "v1"


def _get_oauth_config() -> dict[str, Any]:
    """Read OAuth client configuration from Streamlit secrets.

    Expects st.secrets["google_oauth"] to contain:
        - client_id
        - client_secret
        - redirect_uri
    """
    try:
        oauth_secrets = st.secrets["google_oauth"]
    except KeyError:
        raise RuntimeError(
            "Missing [google_oauth] section in Streamlit secrets. "
            "Required keys: client_id, client_secret, redirect_uri."
        )

    required_keys = ("client_id", "client_secret", "redirect_uri")
    missing = [k for k in required_keys if k not in oauth_secrets]
    if missing:
        raise RuntimeError(
            f"Missing keys in st.secrets['google_oauth']: {', '.join(missing)}"
        )

    return {
        "client_id": oauth_secrets["client_id"],
        "client_secret": oauth_secrets["client_secret"],
        "redirect_uri": oauth_secrets["redirect_uri"],
    }


def _build_flow() -> Flow:
    """Construct a google_auth_oauthlib Flow from Streamlit secrets."""
    config = _get_oauth_config()
    client_config = {
        "web": {
            "client_id": config["client_id"],
            "client_secret": config["client_secret"],
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [config["redirect_uri"]],
        }
    }
    flow = Flow.from_client_config(
        client_config,
        scopes=SCOPES,
        redirect_uri=config["redirect_uri"],
    )
    return flow


def get_authorization_url() -> tuple[str, str]:
    """Generate an OAuth2 authorization URL.

    Returns:
        A tuple of (authorization_url, state). The state value should be stored
        in session state and verified when the callback is received.
    """
    flow = _build_flow()
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    return authorization_url, state


def exchange_code_for_tokens(code: str) -> Credentials:
    """Exchange an authorization code for OAuth2 credentials.

    Args:
        code: The authorization code received from Google's OAuth2 callback.

    Returns:
        A google.oauth2.credentials.Credentials object with access and refresh
        tokens populated.

    Side effects:
        Stores the credentials in st.session_state.
    """
    flow = _build_flow()
    flow.fetch_token(code=code)
    credentials = flow.credentials
    _store_credentials(credentials)
    logger.info("Successfully exchanged authorization code for tokens.")
    return credentials


def refresh_access_token(credentials: Credentials) -> Credentials:
    """Refresh an expired access token using the stored refresh token.

    Args:
        credentials: A Credentials object whose access token may be expired.
            Must have a valid refresh_token.

    Returns:
        The refreshed Credentials object.

    Raises:
        RuntimeError: If the credentials have no refresh token or refresh fails.
    """
    if not credentials.refresh_token:
        raise RuntimeError(
            "Cannot refresh: credentials have no refresh token. "
            "Re-authenticate with prompt='consent' to obtain one."
        )

    try:
        credentials.refresh(Request())
    except Exception as exc:
        logger.error("Token refresh failed: %s", exc)
        _clear_credentials()
        raise RuntimeError(
            "Failed to refresh access token. The user may need to re-authenticate."
        ) from exc

    _store_credentials(credentials)
    logger.info("Successfully refreshed access token.")
    return credentials


def _store_credentials(credentials: Credentials) -> None:
    """Persist credentials in Streamlit session state."""
    st.session_state[_SESSION_KEY_CREDENTIALS] = {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": list(credentials.scopes) if credentials.scopes else SCOPES,
        "expiry": credentials.expiry.isoformat() if credentials.expiry else None,
    }


def _clear_credentials() -> None:
    """Remove stored credentials and cached accounts from session state."""
    st.session_state.pop(_SESSION_KEY_CREDENTIALS, None)
    st.session_state.pop(_SESSION_KEY_ACCOUNTS, None)


def _load_credentials() -> Credentials | None:
    """Reconstruct a Credentials object from session state.

    Returns:
        A Credentials object, or None if no credentials are stored.
    """
    cred_data = st.session_state.get(_SESSION_KEY_CREDENTIALS)
    if cred_data is None:
        return None

    expiry = None
    if cred_data.get("expiry"):
        expiry = datetime.fromisoformat(cred_data["expiry"])
        if expiry.tzinfo is not None:
            expiry = expiry.replace(tzinfo=None)

    credentials = Credentials(
        token=cred_data["token"],
        refresh_token=cred_data.get("refresh_token"),
        token_uri=cred_data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=cred_data.get("client_id"),
        client_secret=cred_data.get("client_secret"),
        scopes=cred_data.get("scopes"),
    )
    credentials.expiry = expiry
    return credentials


def _ensure_valid_credentials(credentials: Credentials) -> Credentials:
    """Return valid credentials, refreshing if expired.

    Args:
        credentials: Possibly-expired Credentials object.

    Returns:
        A Credentials object with a valid (non-expired) access token.
    """
    if credentials.expired and credentials.refresh_token:
        logger.info("Access token expired; refreshing automatically.")
        credentials = refresh_access_token(credentials)
    elif credentials.expired:
        _clear_credentials()
        raise RuntimeError(
            "Access token expired and no refresh token is available. "
            "Please re-authenticate."
        )
    return credentials


def get_authenticated_service() -> Any:
    """Build an authenticated Google Business Profile API service client.

    Loads credentials from session state, refreshes them if expired, and
    returns a googleapiclient Resource for the Account Management API.

    Returns:
        A googleapiclient.discovery.Resource for mybusinessaccountmanagement v1.

    Raises:
        RuntimeError: If the user is not authenticated or tokens cannot be
            refreshed.
    """
    credentials = _load_credentials()
    if credentials is None:
        raise RuntimeError(
            "Not authenticated. Please complete the OAuth2 flow first."
        )

    credentials = _ensure_valid_credentials(credentials)

    service = build(
        _GBP_API_SERVICE,
        _GBP_API_VERSION,
        credentials=credentials,
        cache_discovery=False,
    )
    return service


def list_accounts(credentials: Credentials) -> list[dict[str, Any]]:
    """List all Google Business Profile accounts accessible to the user.

    Supports the agency model by paginating through all accessible accounts,
    including accounts managed on behalf of other organizations.

    Args:
        credentials: Valid OAuth2 credentials.

    Returns:
        A list of account dicts, each containing at minimum 'name',
        'accountName', 'type', and 'accountNumber'.
    """
    credentials = _ensure_valid_credentials(credentials)

    service = build(
        _GBP_API_SERVICE,
        _GBP_API_VERSION,
        credentials=credentials,
        cache_discovery=False,
    )

    all_accounts: list[dict[str, Any]] = []
    page_token: str | None = None

    while True:
        request = service.accounts().list(pageToken=page_token)
        response = request.execute()

        accounts = response.get("accounts", [])
        all_accounts.extend(accounts)

        page_token = response.get("nextPageToken")
        if not page_token:
            break

    # Cache in session state for quick access elsewhere in the app
    st.session_state[_SESSION_KEY_ACCOUNTS] = all_accounts
    logger.info("Found %d accessible GBP account(s).", len(all_accounts))
    return all_accounts


def get_current_credentials() -> Credentials | None:
    """Return the current stored credentials, or None if not authenticated.

    If the stored credentials are expired and a refresh token is available,
    they will be refreshed automatically before being returned.
    """
    credentials = _load_credentials()
    if credentials is None:
        return None

    try:
        credentials = _ensure_valid_credentials(credentials)
    except RuntimeError:
        return None

    return credentials


def is_authenticated() -> bool:
    """Check whether valid credentials exist in session state."""
    return get_current_credentials() is not None


def logout() -> None:
    """Clear all stored authentication state."""
    _clear_credentials()
    logger.info("User logged out; credentials cleared from session state.")
