"""
Page 3: Validate & Review

Runs validation engine on transformed data and allows inline editing to fix errors.
"""

import streamlit as st
import pandas as pd

st.set_page_config(page_title="Validate & Review — GBP Upload", page_icon="✅", layout="wide")


def init_session_state():
    defaults = {
        "transformed_df": None,
        "validation_results": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


init_session_state()

st.title("✅ Validate & Review")
st.markdown("Validate your transformed data against Google Business Profile requirements.")

st.divider()

if st.session_state.transformed_df is None:
    st.warning("No transformed data available. Please upload and transform data first.")
    st.page_link("pages/2_Upload_Transform.py", label="Go to Upload & Transform", icon="📤")
    st.stop()

transformed_df = st.session_state.transformed_df

# --- Run Validation ---
st.subheader("Validation")

if st.button("🔍 Run Validation", type="primary") or st.session_state.validation_results is not None:
    if st.session_state.validation_results is None or st.button("🔄 Re-validate"):
        with st.spinner("Validating records..."):
            from core.validator import validate_dataframe, get_validation_summary

            results = validate_dataframe(transformed_df)
            st.session_state.validation_results = results

    if st.session_state.validation_results:
        results = st.session_state.validation_results
        from core.validator import get_validation_summary

        summary = get_validation_summary(results)

        # Summary dashboard
        st.subheader("Validation Summary")
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.metric("✅ Valid", summary["valid"], help="Ready to push")
        with col2:
            st.metric("⚠️ Warnings", summary["warning"], help="Can push with acknowledgment")
        with col3:
            st.metric("❌ Errors", summary["error"], help="Must fix before push")
        with col4:
            st.metric("🔍 Needs Review", summary["needs_review"], help="Confidence < 0.7 or unverified")

        # Progress bar
        total = len(results)
        valid_pct = summary["valid"] / total if total > 0 else 0
        st.progress(valid_pct, text=f"{summary['valid']}/{total} records valid ({valid_pct:.0%})")

        st.divider()

        # --- Filter Controls ---
        st.subheader("Records")

        filter_status = st.multiselect(
            "Filter by status",
            options=["valid", "warning", "error", "needs_review"],
            default=["error", "warning", "needs_review"],
            format_func=lambda x: {
                "valid": "✅ Valid",
                "warning": "⚠️ Warning",
                "error": "❌ Error",
                "needs_review": "🔍 Needs Review",
            }.get(x, x),
        )

        # Build display dataframe with status
        display_data = []
        for i, result in enumerate(results):
            if result.status in filter_status:
                row_data = transformed_df.iloc[i].to_dict() if i < len(transformed_df) else {}
                row_data["_row_index"] = i
                row_data["_status"] = {
                    "valid": "✅",
                    "warning": "⚠️",
                    "error": "❌",
                    "needs_review": "🔍",
                }.get(result.status, "❓")
                row_data["_issues"] = "; ".join(result.errors + result.warnings)
                display_data.append(row_data)

        if display_data:
            display_df = pd.DataFrame(display_data)

            # Reorder columns to put status first
            priority_cols = ["_status", "_issues", "_row_index"]
            other_cols = [c for c in display_df.columns if c not in priority_cols]
            display_df = display_df[priority_cols + other_cols]

            st.dataframe(display_df, use_container_width=True, height=400)

            # --- Detailed View ---
            st.subheader("Record Details")
            selected_row = st.number_input(
                "Select row to inspect",
                min_value=0,
                max_value=len(results) - 1,
                value=0,
            )

            result = results[selected_row]
            row_data = transformed_df.iloc[selected_row].to_dict() if selected_row < len(transformed_df) else {}

            col_detail, col_issues = st.columns([2, 1])

            with col_detail:
                st.markdown(f"**Row {selected_row}** — Status: {result.status.upper()}")
                for field, value in row_data.items():
                    field_status = result.field_statuses.get(field, "valid")
                    icon = {"valid": "✅", "warning": "⚠️", "error": "❌"}.get(field_status, "")
                    st.text(f"{icon} {field}: {value}")

            with col_issues:
                if result.errors:
                    st.markdown("**❌ Errors:**")
                    for err in result.errors:
                        st.error(err)

                if result.warnings:
                    st.markdown("**⚠️ Warnings:**")
                    for warn in result.warnings:
                        st.warning(warn)

                if not result.errors and not result.warnings:
                    st.success("No issues found.")

            # --- Category Fix Helper ---
            if any("category" in e.lower() for e in result.errors + result.warnings):
                st.divider()
                st.markdown("**🏷️ Category Suggestion:**")
                current_cat = row_data.get("primary_category", "")
                if current_cat:
                    from core.categories import suggest_categories

                    suggestions = suggest_categories(current_cat)
                    if suggestions:
                        selected_cat = st.selectbox(
                            f'Suggestions for "{current_cat}"',
                            options=[s[0] for s in suggestions],
                            format_func=lambda x: f"{x} (match score: {dict(suggestions).get(x, 0)})",
                            key=f"cat_suggest_{selected_row}",
                        )
                        if st.button(f"Apply category: {selected_cat}", key=f"apply_cat_{selected_row}"):
                            st.session_state.transformed_df.at[selected_row, "primary_category"] = selected_cat
                            st.session_state.validation_results = None
                            st.rerun()

        else:
            st.info("No records match the selected filters.")

        # --- Inline Edit ---
        st.divider()
        st.subheader("Inline Edit")
        st.markdown("Edit the transformed data directly to fix errors:")

        edited_df = st.data_editor(
            transformed_df,
            use_container_width=True,
            num_rows="fixed",
            key="validate_editor",
        )
        st.session_state.transformed_df = edited_df

        if st.button("🔄 Re-validate After Edits"):
            st.session_state.validation_results = None
            st.rerun()

        # Ready to push?
        if summary["error"] == 0:
            st.divider()
            st.success(
                f"🎉 All {total} records pass validation "
                f"({summary['warning']} with warnings). Ready to push!"
            )
            st.page_link("pages/4_Push_to_GBP.py", label="Go to Push to GBP", icon="🚀")
        else:
            st.divider()
            st.error(
                f"❌ {summary['error']} record(s) have errors that must be fixed before pushing."
            )
