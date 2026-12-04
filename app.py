import os
import sys
import re
import csv
import html
import base64
import pandas as pd
from dotenv import load_dotenv
import streamlit as st
from google import genai
from google.genai import types

# -----------------------------------------------------------------------------
# Configuration and API Key Handling
# -----------------------------------------------------------------------------
load_dotenv()

st.set_page_config(
    page_title="Noor Skin Clinic",
    page_icon="🌿",
    layout="centered"
)

# Read the API key from environment / .env first, then st.secrets
api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    try:
        api_key = st.secrets.get("GEMINI_API_KEY")
    except Exception:
        api_key = None

if not api_key:
    st.warning(
        "Gemini API key is missing. Please add GEMINI_API_KEY to your `.env` file "
        "or in Streamlit secrets (`.streamlit/secrets.toml`)."
    )
    st.stop()

# Ensure environment variable is set for imported agent logic
os.environ["GEMINI_API_KEY"] = api_key

# Import agent resources, instructions, tools, and helpers from agent.py
import agent
from agent import (
    find_free_slots,
    book_slot,
    find_my_appointments,
    cancel_appointment,
    reschedule_appointment,
    SYSTEM_INSTRUCTION,
    call_gemini_with_retry,
    clean_reply,
    SLOTS_FILE,
    APPOINTMENTS_FILE,
    DOCTOR_NAMES,
    VALID_SLOTS,
    get_clinic_now,
    get_system_instruction,
    has_date_column,
    slots_have_status,
    MAX_DAYS_AHEAD,
)

MODEL_NAME = getattr(agent, "MODEL_NAME", "gemini-3.1-flash-lite")
MUTATING_TOOLS = {"book_slot", "cancel_appointment", "reschedule_appointment"}

# -----------------------------------------------------------------------------
# Custom CSS: Color Tokens, Fraunces / Figtree Typography, and Refined Surfaces
# -----------------------------------------------------------------------------
CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:ital,wght@0,400;0,500;0,600;0,700;1,400&family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,600;0,9..144,700;1,9..144,400&family=Material+Symbols+Rounded:opsz,wght,FILL,GRAD@20..48,100..700,0..1,-50..200&family=Material+Icons&display=swap');

/* Color tokens:
   Porcelain: #F5F8F7
   White: #FFFFFF
   Pine: #14524F
   Apricot: #F2C6A8
   Ink: #1D2B2E
   Moss: #5C7471
   Rose: #9E2A2B / #FDF2F2
*/

html, body {
    color: #1D2B2E;
    background-color: #F5F8F7;
    font-family: 'Figtree', system-ui, -apple-system, sans-serif;
}

/* Limit Figtree to real text elements only, excluding all icon fonts */
p, label, input, textarea, .stMarkdown, [data-testid="stMarkdownContainer"] p, [data-testid="stText"], td, th {
    font-family: 'Figtree', system-ui, -apple-system, sans-serif;
}

/* Explicit rule ensuring all Streamlit Material Icons / Symbols render as glyphs, never text */
[data-testid="stIconMaterial"],
span[data-testid="stIconMaterial"],
span[class*="material"],
span[class*="Material"],
.material-symbols-rounded,
.material-symbols-outlined,
.material-icons,
[data-testid="stExpander"] summary [data-testid="stIconMaterial"],
[data-testid="stExpander"] summary .material-symbols-rounded,
div[data-testid="stChatInputSubmitButton"] [data-testid="stIconMaterial"],
div[data-testid="stChatInputSubmitButton"] .material-symbols-rounded,
div[data-testid="stChatInput"] button [data-testid="stIconMaterial"] {
    font-family: "Material Symbols Rounded", "Material Icons", sans-serif !important;
    font-weight: normal !important;
    font-style: normal !important;
    line-height: 1 !important;
    letter-spacing: normal !important;
    text-transform: none !important;
    display: inline-block !important;
    white-space: nowrap !important;
    word-wrap: normal !important;
    direction: ltr !important;
    -webkit-font-smoothing: antialiased !important;
    text-rendering: optimizeLegibility !important;
    -moz-osx-font-smoothing: grayscale !important;
    font-feature-settings: 'liga' 1 !important;
    width: 1.25rem !important;
    height: 1.25rem !important;
    font-size: 1.25rem !important;
    vertical-align: middle !important;
    overflow: hidden !important;
}

/* Headings in Fraunces */
h1, h2, h3, .fraunces-title {
    font-family: 'Fraunces', Georgia, serif !important;
    color: #14524F !important;
    font-weight: 600 !important;
}

/* Constrain line length under 75 characters with generous line height */
.block-container {
    max-width: 720px !important;
    padding-top: 4.25rem !important;
    padding-bottom: 3rem !important;
    padding-left: 1rem !important;
    padding-right: 1rem !important;
}

header[data-testid="stHeader"] {
    background-color: transparent !important;
    height: 3.5rem !important;
}

/* Header */
.clinic-header {
    margin-top: 0.25rem;
    margin-bottom: 1.25rem;
    overflow: visible !important;
}
.clinic-header-top-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
}
.clinic-header-title {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 2.25rem;
    color: #14524F;
    font-weight: 600;
    line-height: 1.25;
    margin: 0;
    overflow: visible;
}
.clinic-header-meta {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    margin-top: 0.45rem;
    flex-wrap: wrap;
}
.clinic-header-sub {
    font-size: 0.95rem;
    color: #5C7471;
    font-weight: 400;
    line-height: 1.45;
}
.clinic-header-caption {
    font-size: 0.8rem;
    color: #5C7471;
    margin-top: 0.35rem;
    line-height: 1.4;
}
.clinic-header-divider {
    height: 1px;
    background-color: #E2EBE8;
    margin-top: 0.85rem;
    margin-bottom: 0.85rem;
}

/* Trust Line Badge under Title */
.clinic-status-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    background-color: #E6EFE9;
    color: #14524F;
    border: 1px solid rgba(20, 82, 79, 0.22);
    border-radius: 9999px;
    padding: 0.22rem 0.65rem;
    font-size: 0.82rem;
    font-weight: 600;
    line-height: 1;
}
.status-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
}
.status-dot-open {
    background-color: #1D8A66;
    box-shadow: 0 0 0 2px rgba(29, 138, 102, 0.2);
}
.status-dot-closed {
    background-color: #9E2A2B;
    box-shadow: 0 0 0 2px rgba(158, 42, 43, 0.2);
}

/* Top New Chat Button */
div[data-testid="stColumn"] div.stButton button[kind="secondary"][key="btn_top_new_chat"],
div.top-new-chat-wrapper button {
    background-color: #FFFFFF !important;
    border: 1px solid #14524F !important;
    color: #14524F !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    font-size: 0.88rem !important;
    padding: 0.4rem 0.85rem !important;
    box-shadow: none !important;
}
div.top-new-chat-wrapper button:hover {
    background-color: #E2EBE8 !important;
    border-color: #0E3C3A !important;
    color: #0E3C3A !important;
}

/* Visible Keyboard Focus on ALL interactive elements */
button:focus-visible, a:focus-visible, input:focus-visible, textarea:focus-visible {
    outline: 2px solid #14524F !important;
    outline-offset: 2px !important;
}

/* Example Prompts Container */
.example-box {
    margin-bottom: 0.75rem;
    margin-top: 0.5rem;
}
.example-invitation {
    font-size: 0.95rem;
    color: #5C7471;
    font-weight: 500;
    margin-bottom: 0.6rem;
}
.example-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.5rem;
    margin-bottom: 1rem;
}
.example-grid div.stButton button {
    background-color: #FFFFFF !important;
    border: 1px solid rgba(20, 82, 79, 0.28) !important;
    color: #14524F !important;
    border-radius: 9999px !important;
    padding: 0.55rem 0.9rem !important;
    font-size: 0.88rem !important;
    font-weight: 500 !important;
    text-align: center !important;
    box-shadow: 0 1px 2px rgba(20, 82, 79, 0.04) !important;
}
.example-grid div.stButton button:hover {
    background-color: #F2C6A8 !important;
    border-color: #14524F !important;
    color: #14524F !important;
}

/* Chat Messages */
[data-testid="stChatMessage"] {
    background-color: transparent !important;
    padding: 0.5rem 0 !important;
}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]),
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
    justify-content: flex-end !important;
}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) [data-testid="stChatMessageContent"],
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) [data-testid="stChatMessageContent"] {
    background-color: #F2C6A8 !important;
    color: #1D2B2E !important;
    border-radius: 14px 14px 4px 14px !important;
    padding: 0.75rem 1.05rem !important;
    max-width: 82% !important;
    box-shadow: 0 1px 2px rgba(0,0,0,0.04) !important;
    margin-left: auto !important;
}
[data-testid="stChatMessage"]:not(:has([data-testid="chatAvatarIcon-user"])):not(:has([data-testid="stChatMessageAvatarUser"])) [data-testid="stChatMessageContent"] {
    background-color: #FFFFFF !important;
    color: #1D2B2E !important;
    border-radius: 14px 14px 14px 4px !important;
    border: 1px solid #E2EBE8 !important;
    padding: 0.85rem 1.15rem !important;
    max-width: 88% !important;
    box-shadow: 0 1px 3px rgba(20, 82, 79, 0.04) !important;
}

/* Quick-Reply Chips under Agent Reply */
.quick-chips-wrapper {
    margin-top: 0.4rem;
    margin-bottom: 0.75rem;
}
.quick-chips-label {
    font-size: 0.8rem;
    color: #5C7471;
    font-weight: 500;
    margin-bottom: 0.35rem;
}
.quick-chips-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
}
.quick-chips-grid div.stButton button {
    background-color: #FFFFFF !important;
    border: 1px solid #14524F !important;
    color: #14524F !important;
    border-radius: 9999px !important;
    padding: 0.3rem 0.75rem !important;
    font-size: 0.84rem !important;
    font-weight: 600 !important;
    box-shadow: 0 1px 2px rgba(20, 82, 79, 0.04) !important;
}
.quick-chips-grid div.stButton button:hover {
    background-color: #F2C6A8 !important;
    border-color: #14524F !important;
    color: #14524F !important;
}

/* Appointment Slip Component */
.appointment-slip {
    background-color: #FFFFFF;
    border: 1px solid #E2EBE8;
    border-left: 4px solid #14524F;
    border-radius: 10px;
    padding: 1.15rem 1.35rem;
    margin: 0.85rem 0;
    box-shadow: 0 2px 4px rgba(20, 82, 79, 0.05);
    font-family: 'Figtree', sans-serif;
}
.appointment-slip-cancel {
    border-left: 4px solid #9E2A2B !important;
}
.slip-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.75rem;
}
.slip-title {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 1.12rem;
    font-weight: 600;
    color: #14524F;
}
.slip-title-cancel {
    color: #9E2A2B !important;
}
.slip-tag {
    font-size: 0.75rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    font-weight: 600;
    padding: 0.2rem 0.55rem;
    border-radius: 4px;
    background-color: #F2C6A8;
    color: #14524F;
}
.slip-tag-cancel {
    background-color: #FDF2F2 !important;
    color: #9E2A2B !important;
    border: 1px solid #F5C2C7 !important;
}
.slip-grid {
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
}
.slip-row {
    display: flex;
    justify-content: space-between;
    font-size: 0.92rem;
    line-height: 1.4;
}
.slip-row-block {
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
    padding: 0.25rem 0;
}
.slip-label {
    color: #5C7471;
    font-weight: 500;
}
.slip-value {
    color: #1D2B2E;
    font-weight: 600;
    text-align: right;
}
.slip-value-left {
    color: #1D2B2E;
    font-weight: 600;
    text-align: left;
}
.slip-divider {
    border-top: 1px dotted rgba(20, 82, 79, 0.35);
    margin: 0.4rem 0;
}
.slip-fee {
    font-size: 0.95rem;
}

/* Chat Input Refinement */
div[data-testid="stChatInput"] {
    background-color: #FFFFFF !important;
    border: 1.5px solid rgba(20, 82, 79, 0.35) !important;
    border-radius: 28px !important;
    box-shadow: 0 1px 4px rgba(20, 82, 79, 0.05) !important;
    padding: 0.15rem 0.35rem !important;
}
div[data-testid="stChatInput"]:focus-within {
    border-color: #14524F !important;
    box-shadow: 0 0 0 2px rgba(20, 82, 79, 0.18) !important;
}
div[data-testid="stChatInput"] textarea {
    background-color: transparent !important;
    border: none !important;
    box-shadow: none !important;
    color: #1D2B2E !important;
    font-size: 0.95rem !important;
    font-family: 'Figtree', sans-serif !important;
}
div[data-testid="stChatInput"] button {
    border-radius: 50% !important;
    color: #FFFFFF !important;
    background-color: #14524F !important;
    border: none !important;
}
div[data-testid="stChatInput"] button:hover {
    background-color: #0E3C3A !important;
}

/* Sidebar */
[data-testid="stSidebar"] {
    background-color: #FFFFFF !important;
    border-right: 1px solid #E2EBE8;
}

/* Compact Doctor Cards in Sidebar */
.doc-card {
    background-color: #FFFFFF;
    border: 1px solid rgba(20, 82, 79, 0.22);
    border-radius: 10px 10px 0 0;
    padding: 0.65rem 0.8rem;
    display: flex;
    align-items: center;
    gap: 0.85rem;
    box-shadow: 0 1px 2px rgba(20, 82, 79, 0.03);
    font-family: 'Figtree', sans-serif;
}
.doc-card-avatar-img {
    width: 48px;
    height: 48px;
    min-width: 48px;
    min-height: 48px;
    border-radius: 50%;
    object-fit: cover;
    flex-shrink: 0;
}
.doc-card-avatar-initials {
    width: 48px;
    height: 48px;
    min-width: 48px;
    min-height: 48px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-family: 'Fraunces', Georgia, serif;
    font-size: 1.05rem;
    font-weight: 600;
    flex-shrink: 0;
}
.doc-card-info {
    display: flex;
    flex-direction: column;
    gap: 0.12rem;
    min-width: 0;
}
.doc-card-name {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 0.98rem;
    font-weight: 600;
    color: #14524F;
    line-height: 1.25;
    margin: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}
.doc-card-specialty {
    font-size: 0.8rem;
    color: #5C7471;
    font-weight: 500;
    line-height: 1.2;
}
.doc-card-timing-fee {
    font-size: 0.76rem;
    color: #5C7471;
    line-height: 1.2;
}
.doc-card-slots {
    font-size: 0.78rem;
    font-weight: 600;
    color: #14524F;
    margin-top: 0.1rem;
}
.doc-card-slots-booked {
    font-size: 0.78rem;
    font-weight: 600;
    color: #9E2A2B;
    margin-top: 0.1rem;
}
.doc-card-slots-closed {
    font-size: 0.78rem;
    font-weight: 600;
    color: #5C7471;
    margin-top: 0.1rem;
}

/* Sidebar Doctor Book Button attached to card */
div.doc-card-button-wrapper {
    margin-bottom: 0.75rem;
}
div.doc-card-button-wrapper button {
    border-top-left-radius: 0 !important;
    border-top-right-radius: 0 !important;
    border-bottom-left-radius: 10px !important;
    border-bottom-right-radius: 10px !important;
    border-top: none !important;
    border-color: rgba(20, 82, 79, 0.22) !important;
    background-color: #F5F8F7 !important;
    color: #14524F !important;
    font-size: 0.82rem !important;
    font-weight: 600 !important;
    padding: 0.25rem 0.5rem !important;
}
div.doc-card-button-wrapper button:hover {
    background-color: #F2C6A8 !important;
    color: #14524F !important;
}

/* Status / Thinking Box & Expander Theme */
[data-testid="stExpander"] {
    background-color: #FFFFFF !important;
    border: 1px solid rgba(20, 82, 79, 0.22) !important;
    border-radius: 10px !important;
    box-shadow: 0 1px 3px rgba(20, 82, 79, 0.04) !important;
    overflow: hidden !important;
}
[data-testid="stExpander"] details {
    border: none !important;
    background-color: #FFFFFF !important;
}
[data-testid="stExpander"] summary {
    font-family: 'Figtree', system-ui, -apple-system, sans-serif !important;
    color: #14524F !important;
    font-weight: 600 !important;
    font-size: 0.92rem !important;
    background-color: #F5F8F7 !important;
    padding: 0.55rem 0.9rem !important;
}
[data-testid="stExpander"] summary:hover {
    background-color: #E2EBE8 !important;
    color: #14524F !important;
}
[data-testid="stExpander"] summary svg,
[data-testid="stExpander"] summary [data-testid="stIconMaterial"] {
    color: #14524F !important;
}
[data-testid="stExpanderDetails"] {
    background-color: #FFFFFF !important;
    color: #1D2B2E !important;
    font-family: 'Figtree', system-ui, -apple-system, sans-serif !important;
    padding: 0.65rem 0.95rem !important;
}
[data-testid="stExpanderDetails"] p {
    font-family: 'Figtree', system-ui, -apple-system, sans-serif !important;
    color: #1D2B2E !important;
    font-size: 0.88rem !important;
    line-height: 1.45 !important;
    margin-bottom: 0.3rem !important;
}

/* Disable unwanted animations, keep spinner */
*, *::before, *::after {
    transition: none !important;
    animation: none !important;
}
[data-testid="stSpinner"] > div, .stSpinner > div,
[data-testid="stExpander"] summary [data-testid="stSpinner"] > div {
    animation: rotate 0.75s linear infinite !important;
}

/* Mobile responsive adjustments (~390px) */
@media (max-width: 480px) {
    .clinic-header-top-row {
        flex-direction: column;
        align-items: flex-start;
        gap: 0.5rem;
    }
    .clinic-header-title {
        font-size: 1.75rem;
    }
    .example-grid {
        grid-template-columns: 1fr;
    }
    .appointment-slip {
        padding: 1rem 0.9rem;
    }
    .slip-row {
        flex-direction: column;
        gap: 0.15rem;
    }
    .slip-value {
        text-align: left;
    }
}
</style>
"""

st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# Helper Functions for Data, Doctor Cards, and Clinic Status Badge
# -----------------------------------------------------------------------------
DOCTOR_CONFIG = [
    {
        "name": "Dr. Ayesha Khan",
        "first_name": "ayesha",
        "initials": "AK",
        "bg_color": "#F2C6A8",   # Apricot
        "text_color": "#14524F", # Pine
    },
    {
        "name": "Dr. Imran Siddiqui",
        "first_name": "imran",
        "initials": "IS",
        "bg_color": "#14524F",   # Pine
        "text_color": "#FFFFFF", # White
    },
    {
        "name": "Dr. Sana Malik",
        "first_name": "sana",
        "initials": "SM",
        "bg_color": "#E2EBE8",   # Soft Porcelain / Sage tint
        "text_color": "#14524F", # Pine
    },
    {
        "name": "Dr. Farah Naeem",
        "first_name": "farah",
        "initials": "FN",
        "bg_color": "#FCE5D8",   # Soft Peach tint
        "text_color": "#0E3C3A", # Deep Pine
    },
]

def get_clinic_status_badge() -> tuple[str, bool]:
    """Calculate open/closed status badge based on Asia/Karachi time."""
    now = get_clinic_now()
    weekday = now.weekday()  # 0 = Monday, 5 = Saturday, 6 = Sunday
    now_mins = now.hour * 60 + now.minute

    # Open Monday (0) to Saturday (5) from 10:00 AM (600 mins) to 4:40 PM (1000 mins)
    if weekday != 6 and 600 <= now_mins < 1000:
        return "Open now, until 4:40 PM", True
    elif weekday != 6 and now_mins < 600:
        return "Closed now, opens today at 10:00 AM", False
    elif weekday == 5 and now_mins >= 1000:
        return "Closed now, opens Monday at 10:00 AM", False
    elif weekday == 6:
        return "Closed now, opens tomorrow at 10:00 AM", False
    else:
        return "Closed now, opens tomorrow at 10:00 AM", False

def get_doctor_free_counts_today() -> dict:
    """Calculate the number of free appointment slots today for each doctor in Asia/Karachi."""
    now = get_clinic_now()
    if now.weekday() == 6:
        return {doc: "closed" for doc in DOCTOR_NAMES}

    today_str = now.strftime("%Y-%m-%d")
    now_mins = now.hour * 60 + now.minute

    timetable_slots = {doc: [] for doc in DOCTOR_NAMES}
    if os.path.exists(SLOTS_FILE):
        try:
            with open(SLOTS_FILE, mode="r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    d = agent.normalize_doctor(row.get("doctor"))
                    t = row.get("time", "").strip()
                    if d in timetable_slots and t in VALID_SLOTS:
                        timetable_slots[d].append(t)
        except Exception:
            pass

    booked_today = {doc: set() for doc in DOCTOR_NAMES}
    use_dates = has_date_column(APPOINTMENTS_FILE)
    if os.path.exists(APPOINTMENTS_FILE):
        try:
            with open(APPOINTMENTS_FILE, mode="r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    d = agent.normalize_doctor(row.get("doctor"))
                    t = row.get("time", "").strip()
                    status = row.get("status", "booked").strip().lower()
                    if status == "booked" and d in booked_today:
                        if use_dates:
                            if row.get("date", "").strip() == today_str:
                                booked_today[d].add(t)
                        else:
                            booked_today[d].add(t)
        except Exception:
            pass

    slots_status_mode = slots_have_status(SLOTS_FILE)
    counts = {}
    for doc in DOCTOR_NAMES:
        slots = timetable_slots.get(doc, VALID_SLOTS)
        free_count = 0
        for s in slots:
            if not slots_status_mode and s in booked_today[doc]:
                continue
            if now_mins > 0 and agent.SLOT_MINUTES.get(s, 0) <= now_mins:
                continue
            free_count += 1
        counts[doc] = free_count
    return counts

def render_doctor_avatar(first_name: str, initials: str, bg_color: str, text_color: str) -> str:
    """Render doctor avatar: cropped photo if assets/doctors/<first_name>.jpg exists, or stylized initials circle."""
    photo_path = os.path.join(agent.BASE_DIR, "assets", "doctors", f"{first_name}.jpg")
    escaped_fn = html.escape(f"{first_name}.jpg")
    if os.path.exists(photo_path):
        try:
            with open(photo_path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("utf-8")
            return f'<img src="data:image/jpeg;base64,{b64}" alt="{escaped_fn}" class="doc-card-avatar-img" />'
        except Exception:
            pass
    return f'<div class="doc-card-avatar-initials" style="background-color: {bg_color}; color: {text_color};">{html.escape(initials)}</div>'

def format_tool_step_start(fn_name: str, fn_args: dict) -> str:
    """Return a friendly live status line before executing a tool."""
    args = fn_args or {}
    doc = args.get("doctor")
    dt = args.get("date")
    t = args.get("time")
    pat = args.get("patient_name")

    if fn_name == "find_free_slots":
        parts = ["Checking free slots"]
        if doc:
            parts.append(f"for {doc}")
        if t:
            parts.append(f"at {t}")
        if dt:
            parts.append(f"on {dt}")
        return " ".join(parts) + "..."

    if fn_name == "book_slot":
        parts = ["Preparing your booking"]
        if doc:
            parts.append(f"with {doc}")
        if dt:
            parts.append(f"on {dt}")
        if t:
            parts.append(f"at {t}")
        return " ".join(parts) + "..."

    if fn_name == "find_my_appointments":
        if pat:
            return f"Looking up appointments for {pat}..."
        return "Looking up appointments..."

    if fn_name == "cancel_appointment":
        parts = ["Preparing to cancel your appointment"]
        if doc:
            parts.append(f"with {doc}")
        if dt:
            parts.append(f"on {dt}")
        if t:
            parts.append(f"at {t}")
        return " ".join(parts) + "..."

    if fn_name == "reschedule_appointment":
        target_doc = args.get("new_doctor") or doc
        target_dt = args.get("new_date")
        target_t = args.get("new_time")
        parts = ["Preparing to move your appointment"]
        if target_doc:
            parts.append(f"with {target_doc}")
        if target_dt:
            parts.append(f"to {target_dt}")
        if target_t:
            parts.append(f"at {target_t}" if target_dt else f"to {target_t}")
        return " ".join(parts) + "..."

    return f"Running {fn_name}..."

def format_tool_step_result(fn_name: str, fn_args: dict, result: dict) -> str:
    """Return a short plain-language result line after a read-only tool finishes."""
    if not isinstance(result, dict):
        return "Done"

    if fn_name == "find_free_slots":
        if not result.get("success"):
            return str(result.get("error") or "Could not check free slots")
        slots = result.get("free_slots", [])
        if slots:
            count = len(slots)
            return f"Found {count} free slot" if count == 1 else f"Found {count} free slots"
        nearest = result.get("nearest_free_slots", [])
        if nearest:
            return f"No free slots at that time (found {len(nearest)} nearest options)"
        return "No free slots at that time"

    if fn_name == "find_my_appointments":
        if result.get("success") is False and result.get("error"):
            return str(result.get("error"))
        appts = result.get("appointments", [])
        count = result.get("count", len(appts))
        if count == 0:
            return "No active appointments found"
        if count == 1:
            return "Found 1 appointment"
        return f"Found {count} appointments"

    return "Done"

def format_tool_call_plain(fn_name: str, fn_args: dict, result: dict) -> str:
    """Format each tool call in clear, human plain words without raw JSON."""
    if fn_name == "find_free_slots":
        doc = fn_args.get("doctor")
        t = fn_args.get("time")
        dt = fn_args.get("date")
        dt_str = f" on {dt}" if dt else ""
        if result.get("success"):
            slots = result.get("free_slots", [])
            if slots:
                if t and not doc:
                    docs = [s.get("doctor", "") for s in slots if "doctor" in s]
                    unique_docs = list(dict.fromkeys(docs))
                    return f"Checked free slots at {t}{dt_str}: {', '.join(unique_docs)}"
                elif doc and not t:
                    times = [s.get("time", "") for s in slots if "time" in s]
                    shown = ", ".join(times[:6])
                    extra = f" and {len(times) - 6} more" if len(times) > 6 else ""
                    return f"Checked free slots for {doc}{dt_str}: {shown}{extra}"
                elif doc and t:
                    return f"Checked if {doc} is free at {t}{dt_str}: Available"
                else:
                    return f"Checked free slots{dt_str}: {len(slots)} available slots across doctors"
            else:
                nearest = result.get("nearest_free_slots", [])
                if nearest and doc:
                    return f"Checked free slots: {doc} is busy at {t or 'requested time'}{dt_str}; nearest slots: {', '.join(nearest)}"
                return result.get("message", f"Checked free slots: None available for {doc or t or 'requested time'}{dt_str}")
        else:
            return f"Checked free slots: {result.get('error', 'Error reading slots')}"

    elif fn_name == "book_slot":
        doc = fn_args.get("doctor", "")
        t = fn_args.get("time", "")
        dt = fn_args.get("date", "")
        dt_str = f" on {dt}" if dt else ""
        pat = fn_args.get("patient_name", "")
        if result.get("success"):
            return f"Booked appointment with {doc} at {t}{dt_str} for {pat}"
        elif result.get("cancelled"):
            return f"Booking cancelled by patient for {doc} at {t}{dt_str}"
        else:
            return f"Booking check for {doc} at {t}{dt_str}: {result.get('error', 'Could not complete booking')}"

    elif fn_name == "find_my_appointments":
        pat = fn_args.get("patient_name", "")
        count = result.get("count", 0)
        return f"Checked appointments for {pat}: found {count} active booking(s)"

    elif fn_name == "cancel_appointment":
        doc = fn_args.get("doctor", "")
        t = fn_args.get("time", "")
        dt = fn_args.get("date", "")
        dt_str = f" on {dt}" if dt else ""
        pat = fn_args.get("patient_name", "")
        if result.get("success"):
            return f"Cancelled appointment for {pat} with {doc} at {t}{dt_str}"
        elif result.get("cancelled") is False and "decided to keep" in str(result.get("message", "")):
            return f"Patient chose to keep appointment with {doc} at {t}{dt_str}"
        else:
            return f"Cancellation check for {pat}: {result.get('error', 'Could not cancel appointment')}"

    elif fn_name == "reschedule_appointment":
        pat = fn_args.get("patient_name", "")
        old_doc = fn_args.get("doctor", "")
        old_t = fn_args.get("old_time", "")
        new_doc = fn_args.get("new_doctor", old_doc)
        new_t = fn_args.get("new_time", "")
        if result.get("success"):
            return f"Rescheduled appointment for {pat} from {old_doc} at {old_t} to {new_doc} at {new_t}"
        elif result.get("cancelled") is False and "decided to keep" in str(result.get("message", "")):
            return f"Patient chose to keep appointment at {old_t}"
        else:
            return f"Reschedule check for {pat}: {result.get('error', 'Could not reschedule appointment')}"

    return f"Ran tool {fn_name}"

def extract_choices_from_result(fn_name: str, fn_args: dict, result: dict) -> list[str]:
    """Extract up to 6 real choices returned by the tool execution (never invented)."""
    choices = []
    if not isinstance(result, dict):
        return choices

    if fn_name == "find_free_slots":
        # 1. Nearest free slots
        for s in result.get("nearest_free_slots", []):
            if s and s not in choices:
                choices.append(s)
        # 2. Other doctors free at that time
        for d in result.get("other_doctors_free_at_time", []):
            if d and d not in choices:
                choices.append(d)
        # 3. Free slots list
        slots = result.get("free_slots", [])
        if slots:
            docs = list(dict.fromkeys([s.get("doctor") for s in slots if s.get("doctor")]))
            times = list(dict.fromkeys([s.get("time") for s in slots if s.get("time")]))
            if len(docs) > 1 and len(times) == 1:
                for d in docs:
                    if d not in choices:
                        choices.append(d)
            elif len(times) > 1 and len(docs) <= 1:
                for t in times:
                    if t not in choices:
                        choices.append(t)
            elif len(docs) > 1 and len(times) > 1:
                for s in slots:
                    lbl = f"{s.get('doctor')} {s.get('time')}"
                    if lbl not in choices:
                        choices.append(lbl)

    elif fn_name == "find_my_appointments":
        appts = result.get("appointments", [])
        for a in appts:
            doc = a.get("doctor", "")
            t = a.get("time", "")
            dt = a.get("date", "")
            lbl = f"{doc} on {dt} at {t}" if dt else f"{doc} at {t}"
            if lbl not in choices:
                choices.append(lbl)

    elif fn_name == "reschedule_appointment":
        for s in result.get("nearest_free_slots", []):
            if s and s not in choices:
                choices.append(s)

    return choices[:6]

# -----------------------------------------------------------------------------
# Session State Initialization
# -----------------------------------------------------------------------------
if "messages" not in st.session_state:
    st.session_state.messages = []
if "gemini_history" not in st.session_state:
    st.session_state.gemini_history = []
if "pending_action" not in st.session_state:
    st.session_state.pending_action = None
if "last_user_message" not in st.session_state:
    st.session_state.last_user_message = ""
if "confirmed_slip" not in st.session_state:
    st.session_state.confirmed_slip = None
if "last_tool_choices" not in st.session_state:
    st.session_state.last_tool_choices = []

# Global trigger for prompt submission
prompt_to_process = None

# -----------------------------------------------------------------------------
# Layout: Top Header (Title + New Chat Button + Trust Line)
# -----------------------------------------------------------------------------
header_col1, header_col2 = st.columns([4, 1.25])

with header_col1:
    st.markdown('<div class="clinic-header-title">Noor Skin Clinic</div>', unsafe_allow_html=True)

with header_col2:
    st.markdown('<div class="top-new-chat-wrapper">', unsafe_allow_html=True)
    if st.button("New chat", key="btn_top_new_chat", use_container_width=True):
        st.session_state.messages = []
        st.session_state.gemini_history = []
        st.session_state.pending_action = None
        st.session_state.last_user_message = ""
        st.session_state.confirmed_slip = None
        st.session_state.last_tool_choices = []
        st.rerun()
    st.markdown('</div>', unsafe_allow_html=True)

status_badge_text, is_open = get_clinic_status_badge()
dot_class = "status-dot-open" if is_open else "status-dot-closed"

st.markdown(f"""
<div class="clinic-header">
    <div class="clinic-header-meta">
        <span class="clinic-status-badge">
            <span class="status-dot {dot_class}"></span>
            {html.escape(status_badge_text)}
        </span>
        <span class="clinic-header-sub">Skin specialists • Mon to Sat, 10:00 AM – 4:40 PM • Fee: Rs. 2000</span>
    </div>
    <div class="clinic-header-caption">This chat books, reschedules, and cancels appointments. It cannot give medical advice. In an emergency, please visit the nearest hospital.</div>
    <div class="clinic-header-divider"></div>
</div>
""", unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# Layout: Sidebar (Our Doctors Cards ONLY)
# -----------------------------------------------------------------------------
with st.sidebar:
    st.markdown('<div class="fraunces-title" style="font-size: 1.35rem; margin-bottom: 0.85rem;">Our doctors</div>', unsafe_allow_html=True)

    free_counts = get_doctor_free_counts_today()
    for cfg in DOCTOR_CONFIG:
        doc_name = cfg["name"]
        first_name = cfg["first_name"]
        initials = cfg["initials"]
        bg = cfg["bg_color"]
        fg = cfg["text_color"]

        count_val = free_counts.get(doc_name, 0)
        if count_val == "closed":
            slots_class = "doc-card-slots-closed"
            slots_text = "Closed today"
        elif isinstance(count_val, int) and count_val > 0:
            slots_class = "doc-card-slots"
            slots_text = f"Free today: {count_val} slots" if count_val != 1 else "Free today: 1 slot"
        else:
            slots_class = "doc-card-slots-booked"
            slots_text = "Fully booked today"

        avatar_html = render_doctor_avatar(first_name, initials, bg, fg)
        doc_html = f"""
        <div class="doc-card">
            {avatar_html}
            <div class="doc-card-info">
                <div class="doc-card-name">{html.escape(doc_name)}</div>
                <div class="doc-card-specialty">Skin specialist</div>
                <div class="doc-card-timing-fee">Monday to Saturday, Rs. 2000</div>
                <div class="{slots_class}">{slots_text}</div>
            </div>
        </div>
        """
        st.markdown(doc_html, unsafe_allow_html=True)

        st.markdown('<div class="doc-card-button-wrapper">', unsafe_allow_html=True)
        if st.button(f"Book with {doc_name}", key=f"btn_book_doc_{first_name}", use_container_width=True):
            prompt_to_process = f"I want to book with {doc_name}"
        st.markdown('</div>', unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# Chat Conversation Display
# -----------------------------------------------------------------------------
for msg in st.session_state.messages:
    role = msg["role"]
    avatar = "🌿" if role == "Agent" else None

    with st.chat_message(name=role, avatar=avatar):
        st.markdown(msg["content"])

        if role == "Agent":
            tools = msg.get("tools", [])
            with st.expander("What the agent did"):
                if tools:
                    for t in tools:
                        st.markdown(f'<div class="tool-plain-item">{html.escape(t)}</div>', unsafe_allow_html=True)
                else:
                    st.markdown('<div class="tool-plain-item">No tools used for this response.</div>', unsafe_allow_html=True)

# Display confirmed slip if one was just completed
if st.session_state.confirmed_slip:
    slip = st.session_state.confirmed_slip
    action = slip.get("action", "book")

    if action == "book":
        doc_safe = html.escape(str(slip.get("doctor", "")))
        t_safe = html.escape(str(slip.get("time", "")))
        dt_safe = html.escape(str(slip.get("date", "")))
        pat_safe = html.escape(str(slip.get("patient_name", "")))
        dt_line = f'<div class="slip-row"><span class="slip-label">Date</span><span class="slip-value">{dt_safe}</span></div>' if dt_safe else ""

        slip_html = f"""
        <div class="appointment-slip">
            <div class="slip-header">
                <span class="slip-title">Appointment confirmed</span>
                <span class="slip-tag">Booked</span>
            </div>
            <div class="slip-grid">
                <div class="slip-row"><span class="slip-label">Doctor</span><span class="slip-value">{doc_safe}</span></div>
                {dt_line}
                <div class="slip-row"><span class="slip-label">Time</span><span class="slip-value">{t_safe}</span></div>
                <div class="slip-row"><span class="slip-label">Patient</span><span class="slip-value">{pat_safe}</span></div>
                <div class="slip-divider"></div>
                <div class="slip-row slip-fee"><span class="slip-label">Consultation fee</span><span class="slip-value">Rs. 2000</span></div>
            </div>
        </div>
        """
        st.markdown(slip_html, unsafe_allow_html=True)
        st.success(f"Booked: {doc_safe} at {t_safe}" + (f" on {dt_safe}" if dt_safe else "") + f" for {pat_safe}")

    elif action == "cancel":
        doc_safe = html.escape(str(slip.get("doctor", "")))
        t_safe = html.escape(str(slip.get("time", "")))
        dt_safe = html.escape(str(slip.get("date", "")))
        pat_safe = html.escape(str(slip.get("patient_name", "")))
        dt_line = f'<div class="slip-row"><span class="slip-label">Date</span><span class="slip-value">{dt_safe}</span></div>' if dt_safe else ""

        slip_html = f"""
        <div class="appointment-slip appointment-slip-cancel">
            <div class="slip-header">
                <span class="slip-title slip-title-cancel">Appointment cancelled</span>
                <span class="slip-tag slip-tag-cancel">Cancelled</span>
            </div>
            <div class="slip-grid">
                <div class="slip-row"><span class="slip-label">Doctor</span><span class="slip-value">{doc_safe}</span></div>
                {dt_line}
                <div class="slip-row"><span class="slip-label">Time</span><span class="slip-value">{t_safe}</span></div>
                <div class="slip-row"><span class="slip-label">Patient</span><span class="slip-value">{pat_safe}</span></div>
            </div>
        </div>
        """
        st.markdown(slip_html, unsafe_allow_html=True)
        st.success(f"Cancelled: {doc_safe} at {t_safe}" + (f" on {dt_safe}" if dt_safe else "") + f" for {pat_safe}")

    elif action == "reschedule":
        pat_safe = html.escape(str(slip.get("patient_name", "")))
        old_doc_safe = html.escape(str(slip.get("old_doc", "")))
        old_t_safe = html.escape(str(slip.get("old_time", "")))
        old_dt_safe = html.escape(str(slip.get("old_date", "")))
        new_doc_safe = html.escape(str(slip.get("new_doc", "")))
        new_t_safe = html.escape(str(slip.get("new_time", "")))
        new_dt_safe = html.escape(str(slip.get("new_date", "")))

        old_dt_str = f" on {old_dt_safe}" if old_dt_safe else ""
        new_dt_str = f" on {new_dt_safe}" if new_dt_safe else ""

        slip_html = f"""
        <div class="appointment-slip">
            <div class="slip-header">
                <span class="slip-title">Appointment rescheduled</span>
                <span class="slip-tag">Moved</span>
            </div>
            <div class="slip-grid">
                <div class="slip-row-block">
                    <span class="slip-label">Previous</span>
                    <span class="slip-value-left">{old_doc_safe} at {old_t_safe}{old_dt_str}</span>
                </div>
                <div class="slip-divider"></div>
                <div class="slip-row-block">
                    <span class="slip-label">New appointment</span>
                    <span class="slip-value-left">{new_doc_safe} at {new_t_safe}{new_dt_str}</span>
                </div>
                <div class="slip-row"><span class="slip-label">Patient</span><span class="slip-value">{pat_safe}</span></div>
            </div>
        </div>
        """
        st.markdown(slip_html, unsafe_allow_html=True)
        st.success(f"Moved to: {new_doc_safe} at {new_t_safe}{new_dt_str} for {pat_safe}")

    st.session_state.confirmed_slip = None

# -----------------------------------------------------------------------------
# Quick-Reply Chips: Choices from Turn's Tool Results
# -----------------------------------------------------------------------------
if st.session_state.last_tool_choices and not st.session_state.pending_action:
    st.markdown('<div class="quick-chips-wrapper">', unsafe_allow_html=True)
    st.markdown('<div class="quick-chips-label">Suggested options:</div>', unsafe_allow_html=True)
    st.markdown('<div class="quick-chips-grid">', unsafe_allow_html=True)

    n_cols = min(len(st.session_state.last_tool_choices), 3)
    chip_cols = st.columns(n_cols)
    for idx, choice_text in enumerate(st.session_state.last_tool_choices):
        col_target = chip_cols[idx % n_cols]
        with col_target:
            if st.button(choice_text, key=f"quick_chip_{idx}", use_container_width=True):
                prompt_to_process = choice_text
                st.session_state.last_tool_choices = []
                st.rerun()

    st.markdown('</div></div>', unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# Ask Before Acting: Gate for ALL mutating tools (book, cancel, reschedule)
# -----------------------------------------------------------------------------
if st.session_state.pending_action:
    pending = st.session_state.pending_action
    tool_name = pending.get("tool_name")
    args = pending.get("args", {})

    if tool_name == "book_slot":
        doc = args.get("doctor", "the doctor")
        t = args.get("time", "the requested time")
        dt = args.get("date", "")
        pat = args.get("patient_name", "the patient")

        doc_safe = html.escape(str(doc))
        t_safe = html.escape(str(t))
        dt_safe = html.escape(str(dt))
        pat_safe = html.escape(str(pat))
        dt_line = f'<div class="slip-row"><span class="slip-label">Date</span><span class="slip-value">{dt_safe}</span></div>' if dt_safe else ""

        slip_html = f"""
        <div class="appointment-slip">
            <div class="slip-header">
                <span class="slip-title">Confirm your appointment</span>
                <span class="slip-tag">Pending</span>
            </div>
            <div class="slip-grid">
                <div class="slip-row"><span class="slip-label">Doctor</span><span class="slip-value">{doc_safe}</span></div>
                {dt_line}
                <div class="slip-row"><span class="slip-label">Time</span><span class="slip-value">{t_safe}</span></div>
                <div class="slip-row"><span class="slip-label">Patient</span><span class="slip-value">{pat_safe}</span></div>
                <div class="slip-divider"></div>
                <div class="slip-row slip-fee"><span class="slip-label">Consultation fee</span><span class="slip-value">Rs. 2000</span></div>
            </div>
        </div>
        """
        st.markdown(slip_html, unsafe_allow_html=True)

        c1, c2 = st.columns([1, 1])
        with c1:
            if st.button("Confirm booking", type="primary", use_container_width=True):
                with st.spinner("Checking the diary..."):
                    try:
                        res = book_slot(**args)
                    except Exception as e:
                        res = {"success": False, "error": str(e)}

                    tool_plain = format_tool_call_plain("book_slot", args, res)
                    pending["tools_so_far"].append(tool_plain)

                    st.session_state.gemini_history.append(pending["pending_model_content"])
                    st.session_state.gemini_history.append(types.Content(
                        role="user",
                        parts=[types.Part.from_function_response(name="book_slot", response={"result": res})]
                    ))

                    client = genai.Client(api_key=api_key)
                    config = types.GenerateContentConfig(
                        tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment],
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        system_instruction=get_system_instruction(get_clinic_now()),
                        temperature=0.0
                    )

                    try:
                        final_resp = call_gemini_with_retry(client, MODEL_NAME, st.session_state.gemini_history, config)
                        if final_resp.candidates and final_resp.candidates[0].content:
                            st.session_state.gemini_history.append(final_resp.candidates[0].content)
                        reply_text = clean_reply(final_resp.text or "")
                    except Exception:
                        reply_text = f"Your appointment with {doc} at {t} has been confirmed. Thank you for choosing Noor Skin Clinic."

                    st.session_state.messages.append({
                        "role": "Agent",
                        "content": reply_text,
                        "tools": list(pending["tools_so_far"])
                    })

                    if res.get("success"):
                        st.session_state.confirmed_slip = {
                            "action": "book",
                            "doctor": doc,
                            "time": t,
                            "date": dt,
                            "patient_name": pat
                        }

                    st.session_state.pending_action = None
                    st.rerun()

        with c2:
            if st.button("Cancel", type="secondary", use_container_width=True):
                with st.spinner("Checking the diary..."):
                    res = {"success": False, "cancelled": True, "message": "Patient cancelled the booking."}
                    tool_plain = format_tool_call_plain("book_slot", args, res)
                    pending["tools_so_far"].append(tool_plain)

                    st.session_state.gemini_history.append(pending["pending_model_content"])
                    st.session_state.gemini_history.append(types.Content(
                        role="user",
                        parts=[types.Part.from_function_response(name="book_slot", response={"result": res})]
                    ))

                    client = genai.Client(api_key=api_key)
                    config = types.GenerateContentConfig(
                        tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment],
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        system_instruction=get_system_instruction(get_clinic_now()),
                        temperature=0.0
                    )

                    try:
                        final_resp = call_gemini_with_retry(client, MODEL_NAME, st.session_state.gemini_history, config)
                        if final_resp.candidates and final_resp.candidates[0].content:
                            st.session_state.gemini_history.append(final_resp.candidates[0].content)
                        reply_text = clean_reply(final_resp.text or "")
                    except Exception:
                        reply_text = "The booking has been cancelled as requested. Please let me know if you would like another time."

                    st.session_state.messages.append({
                        "role": "Agent",
                        "content": reply_text,
                        "tools": list(pending["tools_so_far"])
                    })

                    st.session_state.pending_action = None
                    st.rerun()

    elif tool_name == "cancel_appointment":
        doc = args.get("doctor", "the doctor")
        t = args.get("time", "the requested time")
        dt = args.get("date", "")
        pat = args.get("patient_name", "the patient")

        doc_safe = html.escape(str(doc))
        t_safe = html.escape(str(t))
        dt_safe = html.escape(str(dt))
        pat_safe = html.escape(str(pat))
        dt_line = f'<div class="slip-row"><span class="slip-label">Date</span><span class="slip-value">{dt_safe}</span></div>' if dt_safe else ""

        slip_html = f"""
        <div class="appointment-slip appointment-slip-cancel">
            <div class="slip-header">
                <span class="slip-title slip-title-cancel">Cancel this appointment?</span>
                <span class="slip-tag slip-tag-cancel">Action required</span>
            </div>
            <div class="slip-grid">
                <div class="slip-row"><span class="slip-label">Doctor</span><span class="slip-value">{doc_safe}</span></div>
                {dt_line}
                <div class="slip-row"><span class="slip-label">Time</span><span class="slip-value">{t_safe}</span></div>
                <div class="slip-row"><span class="slip-label">Patient</span><span class="slip-value">{pat_safe}</span></div>
            </div>
        </div>
        """
        st.markdown(slip_html, unsafe_allow_html=True)

        c1, c2 = st.columns([1, 1])
        with c1:
            if st.button("Confirm cancellation", type="primary", use_container_width=True):
                with st.spinner("Cancelling appointment..."):
                    try:
                        res = cancel_appointment(**args)
                    except Exception as e:
                        res = {"success": False, "error": str(e)}

                    tool_plain = format_tool_call_plain("cancel_appointment", args, res)
                    pending["tools_so_far"].append(tool_plain)

                    st.session_state.gemini_history.append(pending["pending_model_content"])
                    st.session_state.gemini_history.append(types.Content(
                        role="user",
                        parts=[types.Part.from_function_response(name="cancel_appointment", response={"result": res})]
                    ))

                    client = genai.Client(api_key=api_key)
                    config = types.GenerateContentConfig(
                        tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment],
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        system_instruction=get_system_instruction(get_clinic_now()),
                        temperature=0.0
                    )

                    try:
                        final_resp = call_gemini_with_retry(client, MODEL_NAME, st.session_state.gemini_history, config)
                        if final_resp.candidates and final_resp.candidates[0].content:
                            st.session_state.gemini_history.append(final_resp.candidates[0].content)
                        reply_text = clean_reply(final_resp.text or "")
                    except Exception:
                        reply_text = f"Your appointment with {doc} has been cancelled. Feel free to book again anytime."

                    st.session_state.messages.append({
                        "role": "Agent",
                        "content": reply_text,
                        "tools": list(pending["tools_so_far"])
                    })

                    if res.get("success"):
                        st.session_state.confirmed_slip = {
                            "action": "cancel",
                            "doctor": doc,
                            "time": t,
                            "date": dt,
                            "patient_name": pat
                        }

                    st.session_state.pending_action = None
                    st.rerun()

        with c2:
            if st.button("Keep appointment", type="secondary", use_container_width=True):
                with st.spinner("Keeping appointment..."):
                    res = {"success": False, "cancelled": False, "message": "Patient decided to keep the appointment."}
                    tool_plain = format_tool_call_plain("cancel_appointment", args, res)
                    pending["tools_so_far"].append(tool_plain)

                    st.session_state.gemini_history.append(pending["pending_model_content"])
                    st.session_state.gemini_history.append(types.Content(
                        role="user",
                        parts=[types.Part.from_function_response(name="cancel_appointment", response={"result": res})]
                    ))

                    client = genai.Client(api_key=api_key)
                    config = types.GenerateContentConfig(
                        tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment],
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        system_instruction=get_system_instruction(get_clinic_now()),
                        temperature=0.0
                    )

                    try:
                        final_resp = call_gemini_with_retry(client, MODEL_NAME, st.session_state.gemini_history, config)
                        if final_resp.candidates and final_resp.candidates[0].content:
                            st.session_state.gemini_history.append(final_resp.candidates[0].content)
                        reply_text = clean_reply(final_resp.text or "")
                    except Exception:
                        reply_text = "Your appointment remains scheduled. Let me know if you need any other assistance."

                    st.session_state.messages.append({
                        "role": "Agent",
                        "content": reply_text,
                        "tools": list(pending["tools_so_far"])
                    })

                    st.session_state.pending_action = None
                    st.rerun()

    elif tool_name == "reschedule_appointment":
        old_doc = args.get("doctor", "the doctor")
        old_t = args.get("old_time", "")
        old_dt = args.get("old_date", "")
        new_doc = args.get("new_doctor", old_doc)
        new_t = args.get("new_time", "")
        new_dt = args.get("new_date", old_dt)
        pat = args.get("patient_name", "the patient")

        pat_safe = html.escape(str(pat))
        old_doc_safe = html.escape(str(old_doc))
        old_t_safe = html.escape(str(old_t))
        old_dt_safe = html.escape(str(old_dt))
        new_doc_safe = html.escape(str(new_doc))
        new_t_safe = html.escape(str(new_t))
        new_dt_safe = html.escape(str(new_dt))

        old_dt_str = f" on {old_dt_safe}" if old_dt_safe else ""
        new_dt_str = f" on {new_dt_safe}" if new_dt_safe else ""

        slip_html = f"""
        <div class="appointment-slip">
            <div class="slip-header">
                <span class="slip-title">Move this appointment?</span>
                <span class="slip-tag">Action required</span>
            </div>
            <div class="slip-grid">
                <div class="slip-row-block">
                    <span class="slip-label">Current</span>
                    <span class="slip-value-left">{old_doc_safe} at {old_t_safe}{old_dt_str}</span>
                </div>
                <div class="slip-divider"></div>
                <div class="slip-row-block">
                    <span class="slip-label">New</span>
                    <span class="slip-value-left">{new_doc_safe} at {new_t_safe}{new_dt_str}</span>
                </div>
                <div class="slip-row"><span class="slip-label">Patient</span><span class="slip-value">{pat_safe}</span></div>
            </div>
        </div>
        """
        st.markdown(slip_html, unsafe_allow_html=True)

        c1, c2 = st.columns([1, 1])
        with c1:
            if st.button("Confirm new time", type="primary", use_container_width=True):
                with st.spinner("Rescheduling appointment..."):
                    try:
                        res = reschedule_appointment(**args)
                    except Exception as e:
                        res = {"success": False, "error": str(e)}

                    tool_plain = format_tool_call_plain("reschedule_appointment", args, res)
                    pending["tools_so_far"].append(tool_plain)

                    st.session_state.gemini_history.append(pending["pending_model_content"])
                    st.session_state.gemini_history.append(types.Content(
                        role="user",
                        parts=[types.Part.from_function_response(name="reschedule_appointment", response={"result": res})]
                    ))

                    client = genai.Client(api_key=api_key)
                    config = types.GenerateContentConfig(
                        tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment],
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        system_instruction=get_system_instruction(get_clinic_now()),
                        temperature=0.0
                    )

                    try:
                        final_resp = call_gemini_with_retry(client, MODEL_NAME, st.session_state.gemini_history, config)
                        if final_resp.candidates and final_resp.candidates[0].content:
                            st.session_state.gemini_history.append(final_resp.candidates[0].content)
                        reply_text = clean_reply(final_resp.text or "")
                    except Exception:
                        reply_text = f"Your appointment has been successfully moved to {new_doc} at {new_t}{new_dt_str}."

                    st.session_state.messages.append({
                        "role": "Agent",
                        "content": reply_text,
                        "tools": list(pending["tools_so_far"])
                    })

                    if res.get("success"):
                        st.session_state.confirmed_slip = {
                            "action": "reschedule",
                            "patient_name": pat,
                            "old_doc": old_doc,
                            "old_time": old_t,
                            "old_date": old_dt,
                            "new_doc": new_doc,
                            "new_time": new_t,
                            "new_date": new_dt,
                        }

                    st.session_state.pending_action = None
                    st.rerun()

        with c2:
            if st.button("Keep current time", type="secondary", use_container_width=True):
                with st.spinner("Keeping current appointment..."):
                    res = {"success": False, "cancelled": False, "message": "Patient decided to keep the current appointment time."}
                    tool_plain = format_tool_call_plain("reschedule_appointment", args, res)
                    pending["tools_so_far"].append(tool_plain)

                    st.session_state.gemini_history.append(pending["pending_model_content"])
                    st.session_state.gemini_history.append(types.Content(
                        role="user",
                        parts=[types.Part.from_function_response(name="reschedule_appointment", response={"result": res})]
                    ))

                    client = genai.Client(api_key=api_key)
                    config = types.GenerateContentConfig(
                        tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment],
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        system_instruction=get_system_instruction(get_clinic_now()),
                        temperature=0.0
                    )

                    try:
                        final_resp = call_gemini_with_retry(client, MODEL_NAME, st.session_state.gemini_history, config)
                        if final_resp.candidates and final_resp.candidates[0].content:
                            st.session_state.gemini_history.append(final_resp.candidates[0].content)
                        reply_text = clean_reply(final_resp.text or "")
                    except Exception:
                        reply_text = "Your appointment remains at its original time. Let me know if you need any other help."

                    st.session_state.messages.append({
                        "role": "Agent",
                        "content": reply_text,
                        "tools": list(pending["tools_so_far"])
                    })

                    st.session_state.pending_action = None
                    st.rerun()

# -----------------------------------------------------------------------------
# Four Example Buttons (When Chat is Empty)
# -----------------------------------------------------------------------------
if len(st.session_state.messages) == 0 and not st.session_state.pending_action:
    st.markdown("""
    <div class="example-box">
        <div class="example-invitation">Not sure what to ask? Try one of these.</div>
    </div>
    """, unsafe_allow_html=True)

    example_prompts = [
        "I want to book",
        "I want to reschedule",
        "I want to cancel",
        "At what time is the doctor available?",
    ]

    r1_c1, r1_c2 = st.columns(2)
    with r1_c1:
        if st.button(example_prompts[0], key="ex_btn_0", use_container_width=True):
            prompt_to_process = example_prompts[0]
    with r1_c2:
        if st.button(example_prompts[1], key="ex_btn_1", use_container_width=True):
            prompt_to_process = example_prompts[1]

    r2_c1, r2_c2 = st.columns(2)
    with r2_c1:
        if st.button(example_prompts[2], key="ex_btn_2", use_container_width=True):
            prompt_to_process = example_prompts[2]
    with r2_c2:
        if st.button(example_prompts[3], key="ex_btn_3", use_container_width=True):
            prompt_to_process = example_prompts[3]

# -----------------------------------------------------------------------------
# Chat Input & User Message Handling
# -----------------------------------------------------------------------------
chat_input_val = st.chat_input("Type a message...")
if chat_input_val:
    prompt_to_process = chat_input_val

if prompt_to_process and not st.session_state.pending_action:
    st.session_state.last_user_message = prompt_to_process
    st.session_state.last_tool_choices = []

    # 1. Add user message to conversation view
    st.session_state.messages.append({"role": "You", "content": prompt_to_process})

    # 2. Add user message to Gemini conversational history
    st.session_state.gemini_history.append(types.Content(
        role="user",
        parts=[types.Part.from_text(text=prompt_to_process)]
    ))

    # 3. Agent execution loop wrapped in live status display (UX Rule 2)
    tools_executed = []
    final_agent_text = ""
    action_intercepted = False
    turn_failed = False
    new_choices_collected = []

    with st.status("Thinking...", expanded=True) as status:
        def _on_wait(seconds: int):
            status.write(f"Gemini is busy, retrying in {seconds} seconds...")

        try:
            client = genai.Client(api_key=api_key)
            config = types.GenerateContentConfig(
                tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                system_instruction=get_system_instruction(get_clinic_now()),
                temperature=0.0
            )

            tool_map = {
                "find_free_slots": find_free_slots,
                "book_slot": book_slot,
                "find_my_appointments": find_my_appointments,
                "cancel_appointment": cancel_appointment,
                "reschedule_appointment": reschedule_appointment,
            }

            for turn in range(5):
                if turn > 0:
                    status.write("Writing the reply...")
                response = call_gemini_with_retry(
                    client,
                    MODEL_NAME,
                    st.session_state.gemini_history,
                    config,
                    on_wait=_on_wait,
                )

                if response.function_calls:
                    mutating_call = next((fc for fc in response.function_calls if fc.name in MUTATING_TOOLS), None)

                    if mutating_call:
                        # Process non-mutating calls first if any
                        other_calls = [fc for fc in response.function_calls if fc.name not in MUTATING_TOOLS]
                        if other_calls:
                            fc_parts = [p for p in response.candidates[0].content.parts if p.function_call and p.function_call.name not in MUTATING_TOOLS]
                            st.session_state.gemini_history.append(types.Content(role="model", parts=fc_parts))

                            tool_res_parts = []
                            for fc in other_calls:
                                fc_args = fc.args or {}
                                status.write(format_tool_step_start(fc.name, fc_args))
                                fn = tool_map.get(fc.name)
                                res = fn(**fc_args) if fn else {"error": f"Unknown tool '{fc.name}'"}
                                if fc.name in ("find_free_slots", "find_my_appointments"):
                                    status.write(format_tool_step_result(fc.name, fc_args, res))
                                tools_executed.append(format_tool_call_plain(fc.name, fc_args, res))
                                tool_res_parts.append(types.Part.from_function_response(name=fc.name, response={"result": res}))
                            st.session_state.gemini_history.append(types.Content(role="user", parts=tool_res_parts))

                        # Save pending action to st.session_state without running mutating tool
                        args = mutating_call.args or {}
                        status.write(format_tool_step_start(mutating_call.name, args))
                        single_fc_content = types.Content(
                            role="model",
                            parts=[types.Part.from_function_call(name=mutating_call.name, args=args)]
                        )

                        st.session_state.pending_action = {
                            "tool_name": mutating_call.name,
                            "args": args,
                            "pending_model_content": single_fc_content,
                            "tools_so_far": tools_executed,
                        }
                        action_intercepted = True
                        break
                    else:
                        # Read-only search tools (find_free_slots, find_my_appointments)
                        fc_parts = [p for p in response.candidates[0].content.parts if p.function_call is not None]
                        st.session_state.gemini_history.append(types.Content(role="model", parts=fc_parts))

                        tool_response_parts = []
                        for fn_call in response.function_calls:
                            fn_name = fn_call.name
                            fn_args = fn_call.args or {}

                            status.write(format_tool_step_start(fn_name, fn_args))
                            if fn_name in tool_map:
                                result = tool_map[fn_name](**fn_args)
                            else:
                                result = {"error": f"Unknown tool '{fn_name}'"}

                            if fn_name in ("find_free_slots", "find_my_appointments"):
                                status.write(format_tool_step_result(fn_name, fn_args, result))

                            tools_executed.append(format_tool_call_plain(fn_name, fn_args, result))
                            tool_response_parts.append(
                                types.Part.from_function_response(name=fn_name, response={"result": result})
                            )

                            extracted = extract_choices_from_result(fn_name, fn_args, result)
                            for c in extracted:
                                if c not in new_choices_collected:
                                    new_choices_collected.append(c)

                        st.session_state.gemini_history.append(types.Content(role="user", parts=tool_response_parts))
                else:
                    if response.candidates and response.candidates[0].content:
                        st.session_state.gemini_history.append(response.candidates[0].content)
                    final_agent_text = response.text or ""
                    break

            if not action_intercepted:
                if not final_agent_text:
                    status.write("Writing the reply...")
                    summary_resp = call_gemini_with_retry(
                        client,
                        MODEL_NAME,
                        st.session_state.gemini_history,
                        config,
                        on_wait=_on_wait,
                    )
                    if summary_resp.candidates and summary_resp.candidates[0].content:
                        st.session_state.gemini_history.append(summary_resp.candidates[0].content)
                    final_agent_text = summary_resp.text or ""

                cleaned = clean_reply(final_agent_text)
                st.session_state.messages.append({
                    "role": "Agent",
                    "content": cleaned,
                    "tools": tools_executed
                })
                if new_choices_collected:
                    st.session_state.last_tool_choices = new_choices_collected[:6]

            status.update(label="Done", state="complete", expanded=False)
        except Exception:
            turn_failed = True
            status.update(label="Gemini is busy", state="error", expanded=False)

    if turn_failed:
        st.markdown("""
        <div class="amber-warning-box">
            Gemini is busy. Please try again in a moment.
        </div>
        """, unsafe_allow_html=True)
        if st.session_state.last_user_message:
            if st.button("Try again", key="try_again_btn"):
                st.rerun()
    else:
        st.rerun()
