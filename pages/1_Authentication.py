"""
Page 1: Authentication & Account Selection

Handles OAuth2 flow with Google and allows selecting GBP accounts.
"""

import streamlit as st

st.set_page_config(page_title="Authentication — GBP Upload", page_icon="🔐", layout="wide")


def init_session_state():
    defaults = {
        "authenticated": False,
        "credentials": None,
        "accounts": [],
        "selected_accounts": [],
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


init_session_state()

st.title("🔐 Authentication & Account Selection")
st.markdown("Connect your Google account to access Google Business Profile API.")

st.divider()

# Check for OAuth callback
query_params = st.query_params
auth_code = query_params.get("code")

if auth_code and not st.session_state.authenticated:
    st.info("Processing authentication...")
    try:
        from core.auth import exchange_code_for_tokens, list_accounts

        credentials = exchange_code_for_tokens(auth_code)
        st.session_state.credentials = credentials
        st.session_state.authenticated = True

        # Clear the code from URL
        st.query_params.clear()

        # Fetch accounts
        accounts = list_accounts(credentials)
        st.session_state.accounts = accounts

        st.success("Successfully authenticated!")
        st.rerun()
    except Exception as e:
        st.error(f"Authentication failed: {e}")

# Main auth UI
if not st.session_state.authenticated:
    st.subheader("Step 1: Connect Google Account")

    st.markdown("""
    **Prerequisites:**
    - A Google Cloud project with the Business Profile APIs enabled
    - OAuth 2.0 credentials configured in Streamlit secrets
    - Your Google account must have manager access to the GBP accounts you want to manage

    **Required API Scopes:**
    - `business.manage` — Full access to Business Profile data
    """)

    col1, col2 = st.columns([1, 2])

    with col1:
        if st.button("🔗 Connect Google Account", type="primary", use_container_width=True):
            try:
                from core.auth import get_authorization_url

                auth_url = get_authorization_url()
                st.markdown(f'<meta http-equiv="refresh" content="0;url={auth_url}">', unsafe_allow_html=True)
            except Exception as e:
                st.error(f"Failed to generate auth URL: {e}")
                st.info(
                    "Make sure your Google OAuth credentials are configured in "
                    "`.streamlit/secrets.toml` or Streamlit Cloud secrets."
                )

    with col2:
        with st.expander("🔧 Setup Instructions"):
            st.markdown("""
1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project or select existing
3. Enable these APIs:
   - Business Profile APIs (v1)
   - Google Address Validation API
4. Go to **APIs & Services → Credentials**
5. Create an **OAuth 2.0 Client ID** (Web application)
6. Add your Streamlit app URL as authorized redirect URI
7. Add credentials to `.streamlit/secrets.toml`:

```toml
[google_oauth]
client_id = "YOUR_CLIENT_ID"
client_secret = "YOUR_CLIENT_SECRET"
redirect_uri = "https://your-app.streamlit.app/"
```
""")

    # Manual token entry (for development/testing)
    st.divider()
    with st.expander("🛠️ Development: Manual Token Entry"):
        st.caption("For testing purposes, you can paste an access token directly.")
        manual_token = st.text_input("Access Token", type="password")
        if st.button("Use Manual Token"):
            if manual_token:
                from google.oauth2.credentials import Credentials

                creds = Credentials(token=manual_token)
                st.session_state.credentials = creds
                st.session_state.authenticated = True
                try:
                    from core.auth import list_accounts

                    accounts = list_accounts(creds)
                    st.session_state.accounts = accounts
                except Exception as e:
                    st.warning(f"Token accepted but couldn't list accounts: {e}")
                st.rerun()
            else:
                st.warning("Please enter a token.")

else:
    # Authenticated state
    st.success("✅ Google Account Connected", icon="🔗")

    # Account selection
    st.subheader("Step 2: Select Client Accounts")

    if st.session_state.accounts:
        st.markdown(
            f"Found **{len(st.session_state.accounts)}** accessible account(s)."
        )

        account_options = {
            acct.get("name", "Unknown"): acct
            for acct in st.session_state.accounts
        }

        selected = st.multiselect(
            "Select accounts to manage",
            options=list(account_options.keys()),
            default=st.session_state.selected_accounts or None,
            help="Select one or more client accounts for bulk upload.",
        )

        st.session_state.selected_accounts = selected

        if selected:
            st.success(f"Selected {len(selected)} account(s)")

            st.subheader("Selected Accounts")
            for acct_name in selected:
                acct = account_options[acct_name]
                with st.expander(f"📊 {acct_name}"):
                    st.json(acct)
        else:
            st.info("Please select at least one account to continue.")

    else:
        st.warning("No accounts found. This could mean:")
        st.markdown("""
        - Your Google account doesn't have access to any GBP accounts
        - The Business Profile API is not enabled
        - There was an error fetching accounts
        """)

        if st.button("🔄 Retry Fetching Accounts"):
            try:
                from core.auth import list_accounts

                accounts = list_accounts(st.session_state.credentials)
                st.session_state.accounts = accounts
                st.rerun()
            except Exception as e:
                st.error(f"Failed to fetch accounts: {e}")

    st.divider()

    # BiFrost configuration
    st.subheader("Optional: Configure AI Transformation (BiFrost)")
    st.markdown("Connect BiFrost / Pattern AI Agent for intelligent data transformation.")

    col1, col2 = st.columns(2)
    with col1:
        bifrost_endpoint = st.text_input(
            "BiFrost API Endpoint",
            value=st.session_state.get("bifrost_endpoint", ""),
            placeholder="https://api.bifrost.example.com/transform",
        )
        if bifrost_endpoint:
            st.session_state.bifrost_endpoint = bifrost_endpoint

    with col2:
        bifrost_key = st.text_input(
            "BiFrost API Key",
            value=st.session_state.get("bifrost_api_key", ""),
            type="password",
            placeholder="sk-...",
        )
        if bifrost_key:
            st.session_state.bifrost_api_key = bifrost_key

    if st.session_state.get("bifrost_endpoint") and st.session_state.get("bifrost_api_key"):
        st.success("BiFrost configured. AI transformation will be available on the Upload page.")
    else:
        st.info(
            "BiFrost not configured. Manual column mapping will be used as fallback."
        )

    # Disconnect
    st.divider()
    if st.button("🔌 Disconnect Google Account", type="secondary"):
        st.session_state.authenticated = False
        st.session_state.credentials = None
        st.session_state.accounts = []
        st.session_state.selected_accounts = []
        st.rerun()
