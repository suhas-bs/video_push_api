"""
app.py — Meta Video Push Tool (Streamlit)
------------------------------------------
Upload a CSV, configure account IDs in the sidebar, hit Push.
Access token is loaded from .streamlit/secrets.toml (key: META_ACCESS_TOKEN).
"""

import copy
import io
import time

import pandas as pd
import streamlit as st

from meta_api import process_row

# ── Page config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Meta Video Push Tool",
    page_icon="📹",
    layout="wide",
)

# ── Helper: load token from secrets ──────────────────────────────────────────
def get_token() -> str:
    try:
        return st.secrets["META_ACCESS_TOKEN"]
    except (KeyError, FileNotFoundError):
        return ""


# ── Sidebar — Account configuration ──────────────────────────────────────────
with st.sidebar:
    st.title("⚙️ Configuration")
    st.caption("These IDs are pre-filled with Minutes defaults. Edit as needed.")

    ad_account_id = st.text_input(
        "Ad Account ID",
        value="1549883851784009",
        help="Without the 'act_' prefix",
    )
    facebook_page_id = st.text_input(
        "Facebook Page ID",
        value="336701269535125",
    )
    ig_account_id = st.text_input(
        "Instagram Account ID",
        value="17841467737662719",
    )

    st.divider()

    token = get_token()
    if token:
        st.success("✅ Access token loaded from secrets", icon="🔑")
    else:
        st.warning(
            "⚠️ No token found in `.streamlit/secrets.toml`.\n\n"
            "Add `META_ACCESS_TOKEN = \"your_token\"` to that file and restart.",
            icon="🔑",
        )

    st.divider()
    st.caption("**Required CSV columns:**")
    st.code(
        "creator_name\nad_code\ncta_type\ncta_app_install_link\n"
        "cta_app_landing_link\ncampaign_id\nadset_id\nad_name\nproduct_set_id",
        language=None,
    )


# ── Main ──────────────────────────────────────────────────────────────────────
st.title("📹 Meta Video Push Tool")
st.caption("Upload your creator CSV and push Instagram videos to Meta ad sets in one click.")

# ── Upload ────────────────────────────────────────────────────────────────────
uploaded = st.file_uploader("Upload input CSV", type=["csv"])

if uploaded is None:
    st.info("👆 Upload a CSV file to get started.")
    st.stop()

# ── Parse CSV ─────────────────────────────────────────────────────────────────
try:
    df = pd.read_csv(uploaded)
except Exception as e:
    st.error(f"Could not read the CSV: {e}")
    st.stop()

REQUIRED_COLS = {
    "creator_name", "ad_code", "cta_type", "cta_app_install_link",
    "cta_app_landing_link", "campaign_id", "adset_id", "ad_name", "product_set_id",
}
missing = REQUIRED_COLS - set(df.columns)
if missing:
    st.error(f"Missing columns in CSV: `{', '.join(sorted(missing))}`")
    st.stop()

# Clean up product_set_id
df = df[~df["product_set_id"].astype(str).str.strip().isin(["error", "eror", "", "nan"])]
df["product_set_id"] = pd.to_numeric(df["product_set_id"], errors="coerce")

st.success(f"✅ Loaded **{len(df)} rows** from `{uploaded.name}`")

with st.expander("Preview input data", expanded=True):
    st.dataframe(df, use_container_width=True)

# ── Push button ───────────────────────────────────────────────────────────────
col1, col2 = st.columns([2, 5])
with col1:
    run = st.button(
        "🚀 Push Videos to Meta",
        type="primary",
        disabled=not token,
        use_container_width=True,
    )

if not run:
    st.stop()

if not token:
    st.error("Access token is missing. See sidebar instructions.")
    st.stop()

config = {
    "access_token": token,
    "ad_account_id": ad_account_id,
    "facebook_page_id": facebook_page_id,
    "ig_account_id": ig_account_id,
}

rows = df.to_dict("records")
total = len(rows)
results = []

st.divider()
st.subheader(f"Processing {total} rows…")

progress_bar = st.progress(0, text="Starting…")
status_table_placeholder = st.empty()

# Status tracking list — rendered live
live_statuses: list[dict] = []

STATUS_EMOJI = {
    "pending":    "⏳",
    "running":    "🔄",
    "success":    "✅",
    "failed":     "❌",
    "ineligible": "⚠️",
    "skipped":    "⏭️",
}

def render_status_table(statuses: list[dict]):
    rows_for_display = []
    for s in statuses:
        emoji = STATUS_EMOJI.get(s["status"], "")
        rows_for_display.append({
            "Ad Name":       s["ad_name"],
            "Status":        f"{emoji} {s['status'].capitalize()}",
            "Published Ad":  s.get("published_ad_id", "—") or "—",
            "Creative ID":   s.get("creative_id", "—") or "—",
            "Video ID":      s.get("video_id", "—") or "—",
            "Error":         s.get("error_message", "") or "",
        })
    status_table_placeholder.dataframe(
        pd.DataFrame(rows_for_display),
        use_container_width=True,
        hide_index=True,
    )

# Seed the status table with "pending" rows
for row in rows:
    live_statuses.append({
        "ad_name": row.get("ad_name", ""),
        "status": "pending",
        "published_ad_id": None,
        "creative_id": None,
        "video_id": None,
        "error_message": "",
    })

render_status_table(live_statuses)

for i, row in enumerate(rows):
    ad_name = row.get("ad_name", f"Row {i+1}")
    progress_bar.progress((i) / total, text=f"Processing {ad_name} ({i+1}/{total})…")

    # Mark as running
    live_statuses[i]["status"] = "running"
    render_status_table(live_statuses)

    result = process_row(row, config)
    results.append(result)

    # Update live status
    live_statuses[i].update({
        "status":         result.get("status", "failed"),
        "published_ad_id": result.get("published_ad_id"),
        "creative_id":    result.get("creative_id"),
        "video_id":       result.get("video_id"),
        "error_message":  result.get("error_message", ""),
    })
    render_status_table(live_statuses)

progress_bar.progress(1.0, text="Done!")

# ── Summary ───────────────────────────────────────────────────────────────────
st.divider()
result_df = pd.DataFrame(results)

success_count    = (result_df["status"] == "success").sum()
failed_count     = (result_df["status"] == "failed").sum()
ineligible_count = (result_df["status"] == "ineligible").sum()

col_a, col_b, col_c = st.columns(3)
col_a.metric("✅ Success",    success_count)
col_b.metric("❌ Failed",     failed_count)
col_c.metric("⚠️ Ineligible", ineligible_count)

# ── Download results ───────────────────────────────────────────────────────────
output_cols = [
    "creator_name", "ad_name", "adset_id", "campaign_id",
    "status", "error_message",
    "published_ad_id", "creative_id", "video_id",
    "ad_code", "cta_type",
]
download_df = result_df[[c for c in output_cols if c in result_df.columns]]

csv_bytes = download_df.to_csv(index=False).encode("utf-8")
st.download_button(
    label="⬇️ Download Results CSV",
    data=csv_bytes,
    file_name=f"meta_push_results_{pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')}.csv",
    mime="text/csv",
    type="primary",
)
