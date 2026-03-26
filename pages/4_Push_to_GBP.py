"""
Page 4: Push to GBP

Final review and batch push of validated listings to Google Business Profile API.
"""

import streamlit as st
import pandas as pd
import time
import json
from datetime import datetime

st.set_page_config(page_title="Push to GBP — GBP Upload", page_icon="🚀", layout="wide")


def init_session_state():
    defaults = {
        "authenticated": False,
        "credentials": None,
        "selected_accounts": [],
        "transformed_df": None,
        "validation_results": None,
        "push_results": None,
        "push_log": [],
        "push_in_progress": False,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


init_session_state()

st.title("🚀 Push to Google Business Profile")
st.markdown("Review and push validated listings to GBP.")

st.divider()

# --- Pre-flight Checks ---
issues = []
if not st.session_state.authenticated:
    issues.append("Not authenticated. Please connect your Google account first.")
if not st.session_state.selected_accounts:
    issues.append("No accounts selected. Please select accounts on the Authentication page.")
if st.session_state.transformed_df is None:
    issues.append("No transformed data. Please upload and transform data first.")
if st.session_state.validation_results is None:
    issues.append("Data not validated. Please run validation first.")

if issues:
    st.warning("Pre-flight checks failed:")
    for issue in issues:
        st.markdown(f"- {issue}")
    st.stop()

transformed_df = st.session_state.transformed_df
results = st.session_state.validation_results

# Check for errors
from core.validator import get_validation_summary

summary = get_validation_summary(results)

# --- Final Review ---
st.subheader("Final Review")

col1, col2, col3, col4 = st.columns(4)
with col1:
    st.metric("Total Records", len(transformed_df))
with col2:
    st.metric("✅ Valid", summary["valid"])
with col3:
    st.metric("⚠️ Warnings", summary["warning"])
with col4:
    st.metric("❌ Errors", summary["error"])

if summary["error"] > 0:
    st.error(
        f"❌ {summary['error']} record(s) have errors. "
        "Please fix them on the Validate & Review page before pushing."
    )
    skip_errors = st.checkbox(
        "Skip error records and push only valid/warning records",
        value=False,
    )
else:
    skip_errors = False

st.divider()

# --- Account Assignment ---
st.subheader("Account Assignment")

selected_accounts = st.session_state.selected_accounts

if len(selected_accounts) == 1:
    st.info(f"All records will be pushed to: **{selected_accounts[0]}**")
    account_assignment = {i: selected_accounts[0] for i in range(len(transformed_df))}
elif len(selected_accounts) > 1:
    st.markdown("Assign each record to an account:")

    # Check if there's an account column in the data
    account_col = None
    for col in transformed_df.columns:
        if col.lower() in ("account", "account_name", "gbp_account", "client"):
            account_col = col
            break

    if account_col:
        st.info(f'Using column "{account_col}" for account assignment.')
        account_assignment = {}
        for i, row in transformed_df.iterrows():
            val = str(row.get(account_col, ""))
            # Try to match to a selected account
            matched = None
            for acct in selected_accounts:
                if val.lower() in acct.lower() or acct.lower() in val.lower():
                    matched = acct
                    break
            account_assignment[i] = matched or selected_accounts[0]
    else:
        default_account = st.selectbox(
            "Default account for all records",
            options=selected_accounts,
        )
        account_assignment = {i: default_account for i in range(len(transformed_df))}

        st.caption(
            "Tip: Add an 'account' column to your data to assign records to different accounts."
        )
else:
    st.error("No accounts selected.")
    st.stop()

st.divider()

# --- Push Options ---
st.subheader("Push Options")

col1, col2 = st.columns(2)
with col1:
    push_mode = st.radio(
        "Mode",
        options=["Create or Update (smart)", "Create only", "Update only"],
        help="Smart mode checks for existing locations by store code or name+address.",
    )

with col2:
    batch_size = st.slider("Batch size", min_value=1, max_value=20, value=10)
    dry_run = st.checkbox("🧪 Dry run (simulate without API calls)", value=True)

st.divider()

# --- Push Execution ---
st.subheader("Push to GBP")

if dry_run:
    st.info("🧪 **Dry run mode** — No actual API calls will be made.")

if st.button("🚀 Push to Google Business Profile", type="primary", disabled=st.session_state.push_in_progress):
    st.session_state.push_in_progress = True
    st.session_state.push_log = []
    push_results = []

    # Filter records
    records_to_push = []
    for i in range(len(transformed_df)):
        if skip_errors and results[i].status == "error":
            push_results.append({
                "row": i,
                "status": "skipped",
                "message": "Skipped due to validation errors",
            })
            continue
        records_to_push.append((i, transformed_df.iloc[i].to_dict(), account_assignment.get(i)))

    total = len(records_to_push)
    st.markdown(f"Pushing **{total}** records in batches of {batch_size}...")

    progress_bar = st.progress(0, text=f"Preparing... (0/{total})")
    status_container = st.container()

    # Group by account
    from collections import defaultdict

    account_groups = defaultdict(list)
    for idx, record, account in records_to_push:
        account_groups[account].append((idx, record))

    pushed_count = 0
    created_count = 0
    updated_count = 0
    failed_count = 0

    for account_name, account_records in account_groups.items():
        with status_container:
            st.markdown(f"**Processing account: {account_name}**")

        # Process in batches
        for batch_start in range(0, len(account_records), batch_size):
            batch = account_records[batch_start : batch_start + batch_size]

            for idx, record in batch:
                timestamp = datetime.now().isoformat()

                if dry_run:
                    # Simulate
                    result = {
                        "row": idx,
                        "status": "success (dry run)",
                        "action": "create",
                        "message": f"Would create/update: {record.get('business_name', 'Unknown')}",
                        "timestamp": timestamp,
                    }
                    created_count += 1
                else:
                    try:
                        from core.gbp_client import GBPClient

                        client = GBPClient(st.session_state.credentials)

                        if push_mode == "Create only":
                            resp = client.create_location(account_name, record)
                            result = {
                                "row": idx,
                                "status": "success",
                                "action": "create",
                                "message": f"Created: {record.get('business_name', '')}",
                                "location_id": resp.get("name", ""),
                                "timestamp": timestamp,
                            }
                            created_count += 1
                        elif push_mode == "Update only":
                            location = client.search_location(
                                account_name,
                                store_code=record.get("store_code"),
                                title=record.get("business_name"),
                            )
                            if location:
                                resp = client.update_location(location["name"], record)
                                result = {
                                    "row": idx,
                                    "status": "success",
                                    "action": "update",
                                    "message": f"Updated: {record.get('business_name', '')}",
                                    "location_id": location["name"],
                                    "timestamp": timestamp,
                                }
                                updated_count += 1
                            else:
                                result = {
                                    "row": idx,
                                    "status": "skipped",
                                    "action": "update",
                                    "message": f"Not found: {record.get('business_name', '')}",
                                    "timestamp": timestamp,
                                }
                        else:
                            # Smart create or update
                            location = client.search_location(
                                account_name,
                                store_code=record.get("store_code"),
                                title=record.get("business_name"),
                            )
                            if location:
                                resp = client.update_location(location["name"], record)
                                result = {
                                    "row": idx,
                                    "status": "success",
                                    "action": "update",
                                    "message": f"Updated: {record.get('business_name', '')}",
                                    "location_id": location["name"],
                                    "timestamp": timestamp,
                                }
                                updated_count += 1
                            else:
                                resp = client.create_location(account_name, record)
                                result = {
                                    "row": idx,
                                    "status": "success",
                                    "action": "create",
                                    "message": f"Created: {record.get('business_name', '')}",
                                    "location_id": resp.get("name", ""),
                                    "timestamp": timestamp,
                                }
                                created_count += 1
                    except Exception as e:
                        result = {
                            "row": idx,
                            "status": "failed",
                            "action": push_mode.split()[0].lower(),
                            "message": f"Error: {str(e)}",
                            "timestamp": timestamp,
                        }
                        failed_count += 1

                push_results.append(result)
                st.session_state.push_log.append(result)
                pushed_count += 1
                progress_bar.progress(
                    pushed_count / total,
                    text=f"Processing... ({pushed_count}/{total})",
                )

            # Rate limiting pause between batches
            if not dry_run and batch_start + batch_size < len(account_records):
                time.sleep(1)

    progress_bar.progress(1.0, text=f"Complete! ({pushed_count}/{total})")

    st.session_state.push_results = push_results
    st.session_state.push_in_progress = False

    # Summary
    st.divider()
    st.subheader("Push Results")

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("Created", created_count)
    with col2:
        st.metric("Updated", updated_count)
    with col3:
        st.metric("Failed", failed_count)
    with col4:
        st.metric("Skipped", len(push_results) - created_count - updated_count - failed_count)


# --- Results Display ---
if st.session_state.push_results:
    st.divider()
    st.subheader("Detailed Results")

    results_df = pd.DataFrame(st.session_state.push_results)
    st.dataframe(results_df, use_container_width=True)

    # Filter failed
    failed = [r for r in st.session_state.push_results if r["status"] == "failed"]
    if failed:
        with st.expander(f"❌ {len(failed)} Failed Records", expanded=True):
            for f in failed:
                st.error(f"Row {f['row']}: {f['message']}")

        if st.button("🔄 Retry Failed Records"):
            st.info("Retry functionality — re-run push with only failed rows.")

    # Download results
    st.divider()
    st.subheader("Export")

    col1, col2 = st.columns(2)
    with col1:
        results_csv = results_df.to_csv(index=False).encode("utf-8")
        st.download_button(
            "📄 Download Results CSV",
            data=results_csv,
            file_name=f"gbp_push_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
            mime="text/csv",
            use_container_width=True,
        )

    with col2:
        audit_log = json.dumps(st.session_state.push_log, indent=2, default=str)
        st.download_button(
            "📋 Download Audit Log",
            data=audit_log.encode("utf-8"),
            file_name=f"gbp_audit_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            mime="application/json",
            use_container_width=True,
        )
