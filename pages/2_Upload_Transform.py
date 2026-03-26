"""
Page 2: Upload & Transform

Handles file upload, AI transformation (BiFrost), and manual column mapping fallback.
"""

import streamlit as st
import pandas as pd

st.set_page_config(page_title="Upload & Transform — GBP Upload", page_icon="📤", layout="wide")


def init_session_state():
    defaults = {
        "raw_df": None,
        "transformed_df": None,
        "column_mapping": None,
        "transform_warnings": [],
        "transform_summary": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


init_session_state()

st.title("📤 Upload & Transform")
st.markdown("Upload your client CSV/XLSX file and transform it to GBP-ready format.")

st.divider()

# --- File Upload ---
st.subheader("Step 1: Upload File")

uploaded_file = st.file_uploader(
    "Drag and drop your file here",
    type=["csv", "xlsx", "xls"],
    help="Supported formats: CSV, XLSX, XLS. Max 50MB.",
)

if uploaded_file is not None:
    try:
        from utils.data_utils import load_file, clean_column_names

        raw_df = load_file(uploaded_file)
        raw_df = clean_column_names(raw_df)
        st.session_state.raw_df = raw_df

        st.success(f"Loaded {len(raw_df)} rows × {len(raw_df.columns)} columns")

        # Preview
        st.subheader("Raw Data Preview")
        st.dataframe(raw_df.head(10), use_container_width=True)

        st.caption(f"Columns: {', '.join(raw_df.columns.tolist())}")

    except Exception as e:
        st.error(f"Failed to load file: {e}")

# --- Transformation ---
if st.session_state.raw_df is not None:
    st.divider()
    st.subheader("Step 2: Transform Data")

    raw_df = st.session_state.raw_df

    # Choose transformation method
    bifrost_available = bool(
        st.session_state.get("bifrost_endpoint") and st.session_state.get("bifrost_api_key")
    )

    if bifrost_available:
        tab_ai, tab_manual = st.tabs(["🤖 AI Transform (BiFrost)", "🔧 Manual Mapping"])
    else:
        tab_manual = st.container()
        tab_ai = None
        st.info(
            "BiFrost not configured. Using manual column mapping. "
            "Configure BiFrost on the Authentication page for AI-powered transformation."
        )

    # --- AI Transform Tab ---
    if tab_ai is not None:
        with tab_ai:
            st.markdown(
                "BiFrost AI will automatically map columns, normalize data, "
                "and transform your file to GBP-ready format."
            )

            if st.button("🤖 Transform with AI", type="primary"):
                with st.spinner("Sending data to BiFrost for transformation..."):
                    try:
                        from core.transformer import transform_with_bifrost

                        result = transform_with_bifrost(
                            raw_df,
                            api_key=st.session_state.bifrost_api_key,
                            endpoint_url=st.session_state.bifrost_endpoint,
                        )

                        st.session_state.transformed_df = result["dataframe"]
                        st.session_state.transform_warnings = result.get("warnings", [])
                        st.session_state.transform_summary = result.get("summary", {})

                        st.success("Transformation complete!")
                    except Exception as e:
                        st.error(f"AI transformation failed: {e}")
                        st.info("Try using manual column mapping instead.")

            # Show summary if available
            if st.session_state.transform_summary:
                summary = st.session_state.transform_summary
                col1, col2, col3 = st.columns(3)
                with col1:
                    st.metric("Total Records", summary.get("total_records", 0))
                with col2:
                    st.metric("Complete Records", summary.get("complete_records", 0))
                with col3:
                    st.metric("With Warnings", summary.get("records_with_warnings", 0))

    # --- Manual Mapping Tab ---
    with (tab_manual if bifrost_available else tab_manual):
        from core.transformer import GBP_FIELDS

        st.markdown(
            "Map your file's columns to GBP fields. "
            "Unmapped columns will be skipped."
        )

        # Build mapping UI
        mapping = {}
        gbp_field_options = ["-- Skip --"] + list(GBP_FIELDS.keys())

        # Auto-detect mappings
        from core.transformer import auto_detect_mapping

        auto_map = auto_detect_mapping(raw_df.columns.tolist())

        st.markdown("**Column Mapping:**")
        cols_per_row = 3
        raw_cols = raw_df.columns.tolist()

        for i in range(0, len(raw_cols), cols_per_row):
            cols = st.columns(cols_per_row)
            for j, col_widget in enumerate(cols):
                idx = i + j
                if idx >= len(raw_cols):
                    break
                raw_col = raw_cols[idx]
                default_idx = 0
                if raw_col in auto_map and auto_map[raw_col] in gbp_field_options:
                    default_idx = gbp_field_options.index(auto_map[raw_col])

                with col_widget:
                    selected = st.selectbox(
                        f"📋 {raw_col}",
                        options=gbp_field_options,
                        index=default_idx,
                        key=f"map_{raw_col}",
                    )
                    if selected != "-- Skip --":
                        mapping[raw_col] = selected

        st.session_state.column_mapping = mapping

        if mapping:
            st.markdown(f"**Mapped {len(mapping)} columns:**")
            for src, dst in mapping.items():
                st.text(f"  {src} → {dst}")

            if st.button("🔧 Apply Manual Mapping", type="primary"):
                with st.spinner("Applying column mapping and normalization..."):
                    try:
                        from core.transformer import apply_column_mapping, apply_basic_normalization

                        transformed = apply_column_mapping(raw_df, mapping)
                        transformed = apply_basic_normalization(transformed)
                        st.session_state.transformed_df = transformed
                        st.success("Manual mapping applied successfully!")
                    except Exception as e:
                        st.error(f"Mapping failed: {e}")
        else:
            st.warning("Please map at least the required columns to continue.")

# --- Transformed Data Preview ---
if st.session_state.transformed_df is not None:
    st.divider()
    st.subheader("Step 3: Review Transformed Data")

    transformed_df = st.session_state.transformed_df

    # Warnings
    if st.session_state.transform_warnings:
        with st.expander(
            f"⚠️ {len(st.session_state.transform_warnings)} Warning(s)", expanded=True
        ):
            for w in st.session_state.transform_warnings:
                st.warning(w)

    # Show diff if both raw and transformed exist
    if st.session_state.raw_df is not None:
        show_diff = st.checkbox("Show changes from original", value=False)
        if show_diff:
            from utils.data_utils import generate_diff

            try:
                diff_df = generate_diff(st.session_state.raw_df, transformed_df)
                st.dataframe(diff_df, use_container_width=True)
            except Exception as e:
                st.caption(f"Could not generate diff: {e}")

    # Editable preview
    st.markdown("**Transformed Data** (editable):")
    edited_df = st.data_editor(
        transformed_df,
        use_container_width=True,
        num_rows="dynamic",
    )
    st.session_state.transformed_df = edited_df

    st.success(
        f"✅ {len(edited_df)} records ready for validation. "
        "Proceed to the **Validate & Review** page."
    )
