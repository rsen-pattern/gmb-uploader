"""
GBP Bulk Upload Tool — Main Entry Point

A Streamlit Cloud application for bulk creation, update, and management
of Google Business Profile (GBP) listings across multiple client accounts.
"""

import streamlit as st

st.set_page_config(
    page_title="GBP Bulk Upload Tool",
    page_icon="📍",
    layout="wide",
    initial_sidebar_state="expanded",
)


def init_session_state():
    """Initialize all session state variables."""
    defaults = {
        "authenticated": False,
        "credentials": None,
        "accounts": [],
        "selected_accounts": [],
        "raw_df": None,
        "transformed_df": None,
        "validation_results": None,
        "push_results": None,
        "column_mapping": None,
        "bifrost_api_key": None,
        "bifrost_endpoint": None,
        "category_cache": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def render_sidebar():
    """Render the persistent sidebar."""
    with st.sidebar:
        st.image(
            "https://www.gstatic.com/images/branding/product/2x/business_profile_64dp.png",
            width=48,
        )
        st.title("GBP Bulk Upload")

        st.divider()

        # Connection status
        if st.session_state.authenticated:
            st.success("Google Account Connected", icon="🔗")
            if st.session_state.selected_accounts:
                st.caption("Selected accounts:")
                for acct in st.session_state.selected_accounts:
                    st.text(f"• {acct}")
        else:
            st.warning("Not connected", icon="🔒")
            st.caption("Go to Authentication page to connect.")

        st.divider()

        # Navigation
        st.subheader("Navigation")
        st.page_link("pages/1_Authentication.py", label="🔐 Authentication", icon="1️⃣")
        st.page_link("pages/2_Upload_Transform.py", label="📤 Upload & Transform", icon="2️⃣")
        st.page_link("pages/3_Validate_Review.py", label="✅ Validate & Review", icon="3️⃣")
        st.page_link("pages/4_Push_to_GBP.py", label="🚀 Push to GBP", icon="4️⃣")

        st.divider()

        # Template download
        st.subheader("Tools")
        from utils.template_gen import generate_template_csv, generate_template_xlsx

        col1, col2 = st.columns(2)
        with col1:
            st.download_button(
                label="📄 CSV",
                data=generate_template_csv(),
                file_name="gbp_template.csv",
                mime="text/csv",
                help="Download blank CSV template",
                use_container_width=True,
            )
        with col2:
            st.download_button(
                label="📊 XLSX",
                data=generate_template_xlsx(),
                file_name="gbp_template.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                help="Download blank XLSX template",
                use_container_width=True,
            )

        st.divider()

        # Help section
        with st.expander("📖 Field Reference"):
            st.markdown("""
**Required Fields:**
- **Store Code** — Unique ID per location
- **Business Name** — 3-100 chars, title case
- **Primary Category** — Exact Google taxonomy match
- **Address** — Line 1, City, State, Postal, Country
- **Phone** — E.164 format (+61...)
- **Website** — Full URL with https://

**Optional Fields:**
- Secondary Categories (max 9)
- Description (max 750 chars)
- Operating Hours (24h format)
- Service Area
- Products & Services
- Photos (Logo, Cover, Additional)
""")


def main():
    init_session_state()
    render_sidebar()

    # Main page content
    st.title("📍 GBP Bulk Upload Tool")
    st.markdown(
        "Bulk create, update, and manage Google Business Profile listings "
        "across multiple client accounts."
    )

    # Quick status cards
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric(
            "Connection",
            "Connected" if st.session_state.authenticated else "Not Connected",
        )

    with col2:
        rows = len(st.session_state.raw_df) if st.session_state.raw_df is not None else 0
        st.metric("Uploaded Rows", rows)

    with col3:
        rows = (
            len(st.session_state.transformed_df)
            if st.session_state.transformed_df is not None
            else 0
        )
        st.metric("Transformed Rows", rows)

    with col4:
        if st.session_state.validation_results:
            valid = sum(
                1
                for r in st.session_state.validation_results
                if r.status == "valid"
            )
            st.metric("Valid Records", valid)
        else:
            st.metric("Valid Records", 0)

    st.divider()

    # Getting started guide
    st.subheader("Getting Started")
    st.markdown("""
1. **🔐 Authenticate** — Connect your Google account with GBP access
2. **📤 Upload & Transform** — Upload your client CSV/XLSX and transform it to GBP format
3. **✅ Validate & Review** — Review validation results and fix any errors
4. **🚀 Push to GBP** — Push validated listings to Google Business Profile
""")

    # Workflow steps with status
    steps = [
        ("Authentication", st.session_state.authenticated),
        ("Data Uploaded", st.session_state.raw_df is not None),
        ("Data Transformed", st.session_state.transformed_df is not None),
        ("Validation Complete", st.session_state.validation_results is not None),
        ("Pushed to GBP", st.session_state.push_results is not None),
    ]

    st.subheader("Workflow Progress")
    for step_name, completed in steps:
        if completed:
            st.markdown(f"✅ ~~{step_name}~~")
        else:
            st.markdown(f"⬜ {step_name}")


if __name__ == "__main__":
    main()
