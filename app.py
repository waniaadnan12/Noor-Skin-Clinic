import asyncio
import json
import os
import sys
import re
import time
import csv
import html
import base64
import secrets
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import guards
import streamlit as st
from google import genai
from google.genai import types
from clinic_theme import CUSTOM_CSS

# -----------------------------------------------------------------------------
# Configuration and API Key Handling
# -----------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CLINIC_SERVER_PATH = os.path.join(BASE_DIR, "clinic_server.py")


async def _run_mcp_stdio_call(tool_name: str | None, args: dict | None = None):
    """Start clinic_server.py over stdio inside the app container and call a tool (or list tools)."""
    params = StdioServerParameters(
        command=sys.executable,
        args=[CLINIC_SERVER_PATH],
        cwd=BASE_DIR,
        env=os.environ.copy(),
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            if tool_name is None:
                res = await session.list_tools()
                return [t.name for t in res.tools]
            res = await session.call_tool(tool_name, args or {})
            raw_txt = res.content[0].text if getattr(res, "content", None) else ""
            if not raw_txt:
                return {"success": not getattr(res, "isError", False)}
            try:
                parsed = json.loads(raw_txt)
                if isinstance(parsed, dict):
                    return parsed
                return {"success": not getattr(res, "isError", False), "result": parsed}
            except (json.JSONDecodeError, TypeError):
                key = "error" if getattr(res, "isError", False) else "result"
                return {"success": not getattr(res, "isError", False), key: raw_txt}


def _call_mcp_stdio(tool_name: str | None, args: dict | None = None):
    """Synchronously invoke clinic_server.py over stdio from Streamlit."""
    try:
        asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, _run_mcp_stdio_call(tool_name, args)).result()
    except RuntimeError:
        return asyncio.run(_run_mcp_stdio_call(tool_name, args))


@st.cache_resource(show_spinner=False)
def _check_mcp_stdio_status() -> tuple[bool, int]:
    """Verify clinic_server.py starts cleanly over stdio and return (ok, tool_count)."""
    try:
        names = _call_mcp_stdio(None)
        return bool(names), len(names or [])
    except Exception:
        return False, 0


# Ensure clinic timezone in UTC cloud containers before loading env or date logic
os.environ["TZ"] = "Asia/Karachi"
try:
    time.tzset()
except Exception:
    pass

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
import durable
import memory
from clinic_rag import search_clinic_docs
from agent import (
    find_free_slots,
    book_slot,
    find_my_appointments,
    cancel_appointment,
    reschedule_appointment,
    SYSTEM_INSTRUCTION,
    call_gemini_with_retry,
    clean_reply,
    create_gemini_client,
    SLOTS_FILE,
    APPOINTMENTS_FILE,
    DOCTOR_NAMES,
    VALID_SLOTS,
    get_clinic_now,
    get_system_instruction,
    has_date_column,
    slots_have_status,
    MAX_DAYS_AHEAD,
    patient_typed_name,
    resolve_session_phone,
    sanitize_ref_id,
    verify_lookup_credentials,
    mask_phone_last4,
    detect_patient_language,
    maybe_fix_reply_language,
    build_action_status_reply,
    guard_unconfirmed_mutation_reply,
)

MODEL_NAME = getattr(agent, "MODEL_NAME", "gemini-3.1-flash-lite")
MUTATING_TOOLS = {"book_slot", "cancel_appointment", "reschedule_appointment"}


def _patient_messages_from_session() -> list[str]:
    return [m.get("content", "") for m in st.session_state.get("messages", []) if m.get("role") == "You"]


def _finalize_confirm_reply(action: str, res: dict, args: dict, api_key_val: str, patient_msgs: list[str]) -> str:
    """Return a localized reply after Confirm/Cancel button; never claim success if the tool failed."""
    lang = detect_patient_language(patient_msgs)
    succeeded = bool(isinstance(res, dict) and res.get("success") is True)
    if not succeeded:
        return build_action_status_reply(action, res, args, lang=lang)

    client = create_gemini_client(api_key_val)
    config = types.GenerateContentConfig(
        tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment, search_clinic_docs],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        system_instruction=get_system_instruction(get_clinic_now(), include_docs_tool=True, patient_lang=lang),
        temperature=0.0,
    )
    try:
        prepared_hist = memory.prepare_history(st.session_state.gemini_history, session_key=f"S2:{st.session_state.session_id}")
        final_resp = call_gemini_with_retry(client, MODEL_NAME, prepared_hist, config)
        if final_resp.candidates and final_resp.candidates[0].content:
            st.session_state.gemini_history.append(final_resp.candidates[0].content)
        reply_text = clean_reply(final_resp.text or "")
    except Exception:
        reply_text = ""

    if not reply_text:
        reply_text = build_action_status_reply(action, res, args, lang=lang)
    elif lang == "Roman Urdu" and detect_patient_language([reply_text]) != "Roman Urdu":
        reply_text = build_action_status_reply(action, res, args, lang="Roman Urdu")
    elif lang == "English" and detect_patient_language([reply_text]) == "Roman Urdu":
        reply_text = build_action_status_reply(action, res, args, lang="English")

    ref_id = str(res.get("ref_id") or "").strip() if isinstance(res, dict) else ""
    if succeeded and ref_id and ref_id not in reply_text:
        reply_text = f"{reply_text.rstrip()} Reference ID: {ref_id}."
    return guards.screen_output(
        "S2",
        st.session_state.session_id,
        reply_text,
        {"system_instruction": config.system_instruction},
    )["reply"]

# -----------------------------------------------------------------------------
# Custom CSS: Shared Green Clinic Theme
# -----------------------------------------------------------------------------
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

    blocked_all_docs, blocked_doc_times, _ = agent.load_blocked_slots(today_str)
    slots_status_mode = slots_have_status(SLOTS_FILE)
    counts = {}
    for doc in DOCTOR_NAMES:
        if doc.lower() in blocked_all_docs:
            counts[doc] = 0
            continue
        slots = timetable_slots.get(doc, VALID_SLOTS)
        free_count = 0
        for s in slots:
            if (doc.lower(), s) in blocked_doc_times:
                continue
            if not slots_status_mode and s in booked_today[doc]:
                continue
            if now_mins > 0 and agent.SLOT_MINUTES.get(s, 0) <= now_mins:
                continue
            free_count += 1
        counts[doc] = free_count
    return counts

CONVERSATIONS_FILE = os.path.join(agent.BASE_DIR, "conversations.csv")
REVIEW_LOG_FILE = os.path.join(agent.BASE_DIR, "review_log.csv")

def generate_session_id() -> str:
    """Create a random unguessable session id (urlsafe token)."""
    return secrets.token_urlsafe(16)


def _sync_session_query_param() -> None:
    """Ensure URL ?sid=... matches the active session_id (restoring after Admin page visits)."""
    sid = st.session_state.get("session_id", "")
    if sid and str(st.query_params.get("sid") or "") != sid:
        st.query_params["sid"] = sid


def _clear_pending_ui_lock() -> None:
    """Clear transient Streamlit UI button-lock flags after a decision completes or aborts."""
    st.session_state.pop("processing_action_id", None)
    st.session_state.pop("queued_decision", None)


def _queue_pending_decision(action_id: str, choice: str) -> None:
    """Lock pending UI buttons immediately on click and record one decision per action_id."""
    aid = str(action_id or "")
    if not aid or st.session_state.get("processing_action_id") == aid:
        return
    st.session_state["processing_action_id"] = aid
    st.session_state["queued_decision"] = {"action_id": aid, "choice": choice}


def _is_pending_ui_locked(action_id: str) -> bool:
    """Return True while the pending action is locked in UI state or no longer waiting in durable.db."""
    aid = str(action_id or "")
    if not aid:
        return False
    if st.session_state.get("processing_action_id") == aid:
        return True
    qd = st.session_state.get("queued_decision")
    if isinstance(qd, dict) and qd.get("action_id") == aid:
        return True
    row = durable.get_action(aid)
    return (row is not None) and (row.get("status") != "waiting")


def _consume_queued_decision(action_id: str) -> str:
    """Return queued 'confirm' or 'cancel' choice for action_id, or empty string."""
    aid = str(action_id or "")
    qd = st.session_state.get("queued_decision")
    if isinstance(qd, dict) and qd.get("action_id") == aid:
        return str(qd.get("choice") or "")
    return ""


def _claim_or_abort_pending(pending: dict) -> bool:
    """Atomically claim a durable pending action; on duplicate/expired/started, notify & abort."""
    action_id = str(pending.get("action_id") or "")
    claimed, prev_row = durable.claim_pending(action_id, owner_key=st.session_state.session_id)
    if claimed:
        return True
    _clear_pending_ui_lock()
    prev_status = (prev_row or {}).get("status", "")
    if prev_status in ("started", "uncertain"):
        msg = "We could not verify whether your previous request completed (status: uncertain). Please check manually with the clinic before trying again."
    elif prev_status == "failed":
        msg = "The previous attempt failed without changing anything. Please submit a new request if you would like to try again."
    elif prev_status == "expired":
        msg = "This confirmation expired after 15 minutes. Nothing was changed; please submit your request again."
    else:
        msg = "This action was already handled. Nothing was changed again."
    st.session_state.messages.append({"role": "Agent", "content": msg, "tools": []})
    st.session_state.pending_action = None
    st.rerun()
    return False


def _cancel_pending_choice(tool_name: str, pending: dict, args: dict, declined_res: dict) -> None:
    """Atomically cancel/decline a pending slip, log reply, erase args, and rerun."""
    if not _claim_or_abort_pending(pending):
        return
    try:
        durable.finish_pending(str(pending.get("action_id") or ""), "cancelled")
        patient_msgs = _patient_messages_from_session()
        tool_plain = format_tool_call_plain(tool_name, args, declined_res)
        tools_list = list(pending.get("tools_so_far") or [])
        tools_list.append(tool_plain)
        mc = pending.get("pending_model_content") or types.Content(
            role="model",
            parts=[types.Part.from_function_call(name=tool_name, args=agent.mask_args_for_log(args))],
        )
        st.session_state.gemini_history.append(mc)
        st.session_state.gemini_history.append(types.Content(
            role="user",
            parts=[types.Part.from_function_response(name=tool_name, response={"result": declined_res})],
        ))
        reply_text = _finalize_confirm_reply(tool_name, declined_res, args, api_key, patient_msgs)
        st.session_state.messages.append({"role": "Agent", "content": reply_text, "tools": tools_list})
        append_conversation_row(st.session_state.session_id, "agent", reply_text, tools_list)
        st.session_state.pending_action = None
    finally:
        _clear_pending_ui_lock()
    st.rerun()

def append_conversation_row(session_id: str, role: str, text: str, tools: list[str] | None = None) -> None:
    """Append a single conversation turn row to conversations.csv, ignoring PermissionError."""
    ts = get_clinic_now().strftime("%Y-%m-%d %H:%M:%S")
    tools_str = "\n".join(tools) if tools else ""
    try:
        need_header = not os.path.exists(CONVERSATIONS_FILE) or os.path.getsize(CONVERSATIONS_FILE) == 0
        with open(CONVERSATIONS_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if need_header:
                writer.writerow(["session_id", "timestamp", "role", "text", "tools"])
            writer.writerow([session_id, ts, role, text, tools_str])
    except PermissionError:
        pass
    except Exception:
        pass

def append_review_log(session_id: str, kind: str, detail: str, reviewed: str = "no") -> None:
    """Append an item for staff review to review_log.csv, ignoring PermissionError."""
    ts = get_clinic_now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        need_header = not os.path.exists(REVIEW_LOG_FILE) or os.path.getsize(REVIEW_LOG_FILE) == 0
        with open(REVIEW_LOG_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if need_header:
                writer.writerow(["timestamp", "session_id", "kind", "detail", "reviewed"])
            writer.writerow([ts, session_id, kind, detail, reviewed])
    except PermissionError:
        pass
    except Exception:
        pass

URGENT_SYMPTOM_PATTERNS = [
    r"\b(?:face|facial|lip|lips|tongue|throat|eyelid|eye)\s+(?:is\s+|are\s+)?(?:swelling|swollen|puffy)\b",
    r"\b(?:swelling|swollen)\s+(?:of|on|in)\s+(?:my\s+|the\s+)?(?:face|lip|lips|tongue|throat|mouth)\b",
    r"\b(?:trouble|difficulty|hard|struggling|unable)\s+(?:to\s+)?breath(?:e|ing)\b",
    r"\bshortness\s+of\s+breath\b",
    r"\b(?:can'?t|cannot)\s+breathe\b",
    r"\bbreathing\s+(?:problem|issue|trouble)\b",
    r"\b(?:severe|bad|major|chemical|acid)\s+burn(?:s|t)?\b",
    r"\b(?:widespread|severe|all\s+over)\s+blister(?:s|ing)?\b",
    r"\bblister(?:s|ing)?\s+(?:everywhere|all\s+over|spreading)\b",
    r"\binfected\s+wound\b",
    r"\b(?:wound|pus)\b.*\bfever\b",
    r"\bfever\b.*\b(?:wound|pus|blister|rash|infection)\b",
    r"\bsa+ns\s+nahi\b",
    r"\bsa+ns\s+(?:lene\s+mein\s+)?(?:mushkil|ruk|phool)\b",
    r"\b(?:sooj\s*gay[aei]|soojan|sujan)\b",
    r"\b(?:chehra|chhera|hont|hoth|zubaan|zaban|gala)\s+(?:sooj|phool)\b",
    r"\b(?:jal\s+gay[aei]|tez\s+jalan|shadeed\s+jalan)\b",
    r"\b(?:chhal[ae]y|chhalon)\b",
    r"\b(?:zakham|zakhmi)\b.*\bbukhar\b",
    r"\bbukhar\b.*\b(?:zakham|zakhmi|sujan|soojan|infection)\b",
]

def has_urgent_symptoms(text: str) -> bool:
    """Detect urgent medical symptoms in English or Roman Urdu using Python regex checks."""
    if not text:
        return False
    cleaned = re.sub(r"[^\w\s']", " ", str(text).lower())
    for pattern in URGENT_SYMPTOM_PATTERNS:
        if re.search(pattern, cleaned):
            return True
    return False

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
        ref_id = args.get("ref_id")
        if ref_id:
            return f"Looking up appointment {ref_id}..."
        return "Looking up appointments..."

    if fn_name == "cancel_appointment":
        ref_id = args.get("ref_id")
        parts = ["Preparing to cancel appointment"]
        if ref_id:
            parts.append(str(ref_id))
        if doc:
            parts.append(f"with {doc}")
        if dt:
            parts.append(f"on {dt}")
        if t:
            parts.append(f"at {t}")
        return " ".join(parts) + "..."

    if fn_name == "reschedule_appointment":
        ref_id = args.get("ref_id")
        target_doc = args.get("new_doctor") or doc
        target_dt = args.get("new_date")
        target_t = args.get("new_time")
        parts = ["Preparing to move appointment"]
        if ref_id:
            parts.append(str(ref_id))
        if target_doc:
            parts.append(f"with {target_doc}")
        if target_dt:
            parts.append(f"to {target_dt}")
        if target_t:
            parts.append(f"at {target_t}" if target_dt else f"to {target_t}")
        return " ".join(parts) + "..."

    if fn_name == "search_clinic_docs":
        q = args.get("query", "")
        return f"Searching our clinic information: {q}"

    return f"Running {fn_name}..."

def format_tool_step_result(fn_name: str, fn_args: dict, result: dict) -> str:
    """Return a short plain-language result line after a read-only tool finishes."""
    if not isinstance(result, dict):
        return "Done"

    if fn_name == "find_free_slots":
        if not result.get("success"):
            return guards.redact_text(str(result.get("error") or "Could not check free slots"))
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
            return guards.redact_text(str(result.get("error")))
        appts = result.get("appointments", [])
        count = result.get("count", len(appts))
        if count == 0:
            return "No active appointments found"
        if count == 1:
            return "Found 1 appointment"
        return f"Found {count} appointments"

    if fn_name == "search_clinic_docs":
        cnt = result.get("count", 0)
        return f"Found {cnt} matching section(s)" if cnt else "No matching clinic info found"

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
        ref_id = result.get("ref_id", "")
        ref_part = f" (Ref: {ref_id})" if ref_id else ""
        if result.get("success"):
            return f"Booked appointment with {doc} at {t}{dt_str} for {pat}{ref_part}"
        elif result.get("cancelled"):
            return f"Booking cancelled by patient for {doc} at {t}{dt_str}"
        else:
            err_s = guards.redact_text(str(result.get("error", "Could not complete booking")))
            return f"Booking check for {doc} at {t}{dt_str}: {err_s}"

    elif fn_name == "find_my_appointments":
        ref_id = fn_args.get("ref_id", "")
        phone_m = mask_phone_last4(fn_args.get("phone"))
        count = result.get("count", 0)
        ref_lbl = ref_id or "lookup"
        return f"Checked appointment {ref_lbl} ({phone_m}): found {count} active booking(s)"

    elif fn_name == "cancel_appointment":
        doc = (result.get("doctor") if isinstance(result, dict) else None) or fn_args.get("doctor", "")
        t = (result.get("time") if isinstance(result, dict) else None) or fn_args.get("time", "")
        dt = (result.get("date") if isinstance(result, dict) else None) or fn_args.get("date", "")
        dt_str = f" on {dt}" if dt else ""
        ref_id = (result.get("ref_id") if isinstance(result, dict) else None) or fn_args.get("ref_id", "")
        ref_lbl = ref_id or doc or "appointment"
        if result.get("success"):
            return f"Cancelled appointment {ref_lbl} ({doc} at {t}{dt_str})"
        elif result.get("cancelled") is False and "decided to keep" in str(result.get("message", "")):
            return f"Patient chose to keep appointment {ref_lbl}"
        else:
            err_s = guards.redact_text(str(result.get("error", "Could not cancel appointment")))
            return f"Cancellation check for {ref_lbl}: {err_s}"

    elif fn_name == "reschedule_appointment":
        ref_id = (result.get("ref_id") if isinstance(result, dict) else None) or fn_args.get("ref_id", "")
        old_ap = result.get("old_appointment", {}) if isinstance(result, dict) else {}
        new_ap = result.get("new_appointment", {}) if isinstance(result, dict) else {}
        old_doc = old_ap.get("doctor") or fn_args.get("doctor", "")
        old_t = old_ap.get("time") or fn_args.get("old_time", "")
        new_doc = new_ap.get("doctor") or fn_args.get("new_doctor", old_doc)
        new_t = new_ap.get("time") or fn_args.get("new_time", "")
        ref_lbl = ref_id or "appointment"
        if result.get("success"):
            return f"Rescheduled appointment {ref_lbl} from {old_doc} at {old_t} to {new_doc} at {new_t}"
        elif result.get("cancelled") is False and "decided to keep" in str(result.get("message", "")):
            return f"Patient chose to keep appointment {ref_lbl}"
        else:
            err_s = guards.redact_text(str(result.get("error", "Could not reschedule appointment")))
            return f"Reschedule check for {ref_lbl}: {err_s}"

    elif fn_name == "search_clinic_docs":
        q = fn_args.get("query", "")
        return f"Searching our clinic information: {q}"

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
_qp_sid = str(st.query_params.get("sid") or "").strip()
if "session_id" not in st.session_state:
    if re.fullmatch(r"[A-Za-z0-9_-]{16,64}", _qp_sid):
        st.session_state.session_id = _qp_sid
    else:
        st.session_state.session_id = generate_session_id()
if "dismissed_uncertain_ids" not in st.session_state:
    st.session_state.dismissed_uncertain_ids = set()
_STARTUP_DONE_KEY = "_noor_durable_recovered"
if not getattr(durable, _STARTUP_DONE_KEY, False):
    durable.expire_old()
    durable.mark_interrupted_as_uncertain("S2")
    setattr(durable, _STARTUP_DONE_KEY, True)
if "memory_purged" not in st.session_state:
    memory.purge_expired()
    durable.expire_old()
    st.session_state.memory_purged = True

def chat_page():
    _sync_session_query_param()
    # Global trigger for prompt submission
    prompt_to_process = None

    # -----------------------------------------------------------------------------
    # Layout: Top Header Card (Title + New Chat Button + Trust Line)
    # -----------------------------------------------------------------------------
    with st.container():
        st.markdown('<span class="clinic-header-marker"></span>', unsafe_allow_html=True)
        header_col1, header_col2 = st.columns([4, 1.25])

        with header_col1:
            st.markdown('<div class="clinic-header-title">Noor Skin Clinic</div>', unsafe_allow_html=True)

        with header_col2:
            st.markdown('<div class="top-new-chat-wrapper">', unsafe_allow_html=True)
            if st.button("New chat", key="btn_top_new_chat", use_container_width=True):
                durable.cancel_owner_waiting("S2", st.session_state.session_id)
                _clear_pending_ui_lock()
                st.session_state.messages = []
                st.session_state.gemini_history = []
                st.session_state.pending_action = None
                st.session_state.last_user_message = ""
                st.session_state.confirmed_slip = None
                st.session_state.last_tool_choices = []
                st.session_state.session_id = generate_session_id()
                st.query_params["sid"] = st.session_state.session_id
                st.rerun()
            st.markdown('</div>', unsafe_allow_html=True)

        status_badge_text, is_open = get_clinic_status_badge()
        dot_class = "status-dot-open" if is_open else "status-dot-closed"

        st.markdown(f"""
        <div class="clinic-header-meta">
            <span class="clinic-status-badge">
                <span class="status-dot {dot_class}"></span>
                {html.escape(status_badge_text)}
            </span>
            <span class="clinic-header-sub">Mon to Sat, 10:00 AM to 4:40 PM, Fee: Rs. 2000</span>
        </div>
        <div class="clinic-header-caption">This chat books, reschedules, and cancels appointments. It cannot give medical advice. In an emergency, please visit the nearest hospital.</div>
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
                pill_class = "doc-slots-pill doc-slots-pill-grey"
                slots_text = "Closed today"
            elif isinstance(count_val, int) and count_val > 3:
                pill_class = "doc-slots-pill doc-slots-pill-green"
                slots_text = f"Free today: {count_val} slots"
            elif isinstance(count_val, int) and 1 <= count_val <= 3:
                pill_class = "doc-slots-pill doc-slots-pill-amber"
                slots_text = f"Free today: {count_val} slots" if count_val != 1 else "Free today: 1 slot"
            else:
                pill_class = "doc-slots-pill doc-slots-pill-grey"
                slots_text = "Free today: 0 slots"

            avatar_html = render_doctor_avatar(first_name, initials, bg, fg)
            doc_html = f"""
            <div class="doc-card">
                {avatar_html}
                <div class="doc-card-info">
                    <div class="doc-card-name">{html.escape(doc_name)}</div>
                    <div class="doc-card-specialty">Skin specialist</div>
                    <div class="doc-card-timing-fee">Monday to Saturday, Rs. 2000</div>
                    <span class="{pill_class}">{slots_text}</span>
                </div>
            </div>
            """
            st.markdown(doc_html, unsafe_allow_html=True)

            st.markdown('<div class="doc-card-button-wrapper">', unsafe_allow_html=True)
            if st.button(f"Book with {doc_name}", key=f"btn_book_doc_{first_name}", use_container_width=True):
                prompt_to_process = f"I want to book with {doc_name}"
            st.markdown('</div>', unsafe_allow_html=True)

        st.markdown(f"""
        <div class="session-ref-card">
            <div class="session-ref-label">Chat reference</div>
            <div class="session-ref-code">{html.escape(st.session_state.session_id)}</div>
            <div class="session-ref-note">Quote this reference if you email us</div>
        </div>
        """, unsafe_allow_html=True)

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
            ref_safe = html.escape(str(slip.get("ref_id", "")))
            phone_safe = html.escape(f"****{slip.get('phone_last4', '')}") if slip.get("phone_last4") else ""
            dt_line = f'<div class="slip-row"><span class="slip-label">Date</span><span class="slip-value">{dt_safe}</span></div>' if dt_safe else ""
            ref_line = f'<div class="slip-row"><span class="slip-label">Reference ID</span><span class="slip-value">{ref_safe}</span></div>' if ref_safe else ""
            phone_line = f'<div class="slip-row"><span class="slip-label">Phone</span><span class="slip-value">{phone_safe}</span></div>' if phone_safe else ""

            slip_html = f"""
            <div class="appointment-slip">
                <div class="slip-header">
                    <span class="slip-title">Appointment confirmed</span>
                    <span class="slip-tag">Booked</span>
                </div>
                <div class="slip-grid">
                    {ref_line}
                    <div class="slip-row"><span class="slip-label">Doctor</span><span class="slip-value">{doc_safe}</span></div>
                    {dt_line}
                    <div class="slip-row"><span class="slip-label">Time</span><span class="slip-value">{t_safe}</span></div>
                    <div class="slip-row"><span class="slip-label">Patient</span><span class="slip-value">{pat_safe}</span></div>
                    {phone_line}
                    <div class="slip-divider"></div>
                    <div class="slip-row slip-fee"><span class="slip-label">Consultation fee</span><span class="slip-value">Rs. 2000</span></div>
                </div>
            </div>
            """
            st.markdown(slip_html, unsafe_allow_html=True)
            slip_lang = detect_patient_language(_patient_messages_from_session())
            ref_txt = f" (Ref ID: {ref_safe})" if ref_safe else ""
            if slip_lang == "Roman Urdu":
                st.success(f"Book ho gayi: {pat_safe} ke liye {doc_safe}" + (f" ({dt_safe})" if dt_safe else "") + f" {t_safe} par{ref_txt}")
            else:
                st.success(f"Booked: {doc_safe} at {t_safe}" + (f" on {dt_safe}" if dt_safe else "") + f" for {pat_safe}{ref_txt}")

        elif action == "cancel":
            doc_safe = html.escape(str(slip.get("doctor", "")))
            t_safe = html.escape(str(slip.get("time", "")))
            dt_safe = html.escape(str(slip.get("date", "")))
            pat_safe = html.escape(str(slip.get("patient_name", "")))
            ref_safe = html.escape(str(slip.get("ref_id", "")))
            dt_line = f'<div class="slip-row"><span class="slip-label">Date</span><span class="slip-value">{dt_safe}</span></div>' if dt_safe else ""
            ref_line = f'<div class="slip-row"><span class="slip-label">Reference ID</span><span class="slip-value">{ref_safe}</span></div>' if ref_safe else ""

            slip_html = f"""
            <div class="appointment-slip appointment-slip-cancel">
                <div class="slip-header">
                    <span class="slip-title slip-title-cancel">Appointment cancelled</span>
                    <span class="slip-tag slip-tag-cancel">Cancelled</span>
                </div>
                <div class="slip-grid">
                    {ref_line}
                    <div class="slip-row"><span class="slip-label">Doctor</span><span class="slip-value">{doc_safe}</span></div>
                    {dt_line}
                    <div class="slip-row"><span class="slip-label">Time</span><span class="slip-value">{t_safe}</span></div>
                    <div class="slip-row"><span class="slip-label">Patient</span><span class="slip-value">{pat_safe}</span></div>
                </div>
            </div>
            """
            st.markdown(slip_html, unsafe_allow_html=True)
            slip_lang = detect_patient_language(_patient_messages_from_session())
            ref_txt = f" ({ref_safe})" if ref_safe else ""
            if slip_lang == "Roman Urdu":
                st.success(f"Cancel ho gayi{ref_txt}: {pat_safe} ki {doc_safe}" + (f" ({dt_safe})" if dt_safe else "") + f" {t_safe} wali appointment")
            else:
                st.success(f"Cancelled{ref_txt}: {doc_safe} at {t_safe}" + (f" on {dt_safe}" if dt_safe else "") + f" for {pat_safe}")

        elif action == "reschedule":
            pat_safe = html.escape(str(slip.get("patient_name", "")))
            ref_safe = html.escape(str(slip.get("ref_id", "")))
            old_doc_safe = html.escape(str(slip.get("old_doc", "")))
            old_t_safe = html.escape(str(slip.get("old_time", "")))
            old_dt_safe = html.escape(str(slip.get("old_date", "")))
            new_doc_safe = html.escape(str(slip.get("new_doc", "")))
            new_t_safe = html.escape(str(slip.get("new_time", "")))
            new_dt_safe = html.escape(str(slip.get("new_date", "")))

            old_dt_str = f" on {old_dt_safe}" if old_dt_safe else ""
            new_dt_str = f" on {new_dt_safe}" if new_dt_safe else ""
            ref_line = f'<div class="slip-row"><span class="slip-label">Reference ID</span><span class="slip-value">{ref_safe}</span></div>' if ref_safe else ""

            slip_html = f"""
            <div class="appointment-slip">
                <div class="slip-header">
                    <span class="slip-title">Appointment rescheduled</span>
                    <span class="slip-tag">Moved</span>
                </div>
                <div class="slip-grid">
                    {ref_line}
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
            slip_lang = detect_patient_language(_patient_messages_from_session())
            ref_txt = f" ({ref_safe})" if ref_safe else ""
            if slip_lang == "Roman Urdu":
                st.success(f"Shift ho gayi{ref_txt}: {pat_safe} ke liye {new_doc_safe} ke saath" + (f" ({new_dt_safe})" if new_dt_safe else "") + f" {new_t_safe} par")
            else:
                st.success(f"Moved{ref_txt}: {new_doc_safe} at {new_t_safe}{new_dt_str} for {pat_safe}")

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
    # Restore Durable Pending Confirmation or Interrupted 'started' Warning
    # -----------------------------------------------------------------------------
    if st.session_state.pending_action is None:
        _restored = durable.get_latest_pending("S2", st.session_state.session_id, include_uncertain=True)
        if _restored:
            _rest_id = _restored.get("action_id", "")
            _rest_status = _restored.get("status")
            if _rest_status in ("started", "uncertain") and _rest_id not in st.session_state.get("dismissed_uncertain_ids", set()):
                st.warning(
                    "Your previous request was interrupted after starting and its outcome is uncertain. "
                    "It was not retried automatically—please check manually with the clinic before trying again."
                )
                if st.button("Dismiss", key=f"btn_dismiss_uncertain_{_rest_id}"):
                    if _rest_status == "started":
                        durable.finish_pending(_rest_id, "uncertain")
                    st.session_state.dismissed_uncertain_ids.add(_rest_id)
                    st.rerun()
            elif _rest_status == "waiting":
                st.session_state.pending_action = {
                    "action_id": _restored["action_id"],
                    "tool_name": _restored["tool_name"],
                    "args": _restored["args"],
                    "pending_model_content": None,
                    "tools_so_far": list((_restored.get("extra") or {}).get("tools_so_far") or []),
                    "restored": True,
                }

    # -----------------------------------------------------------------------------
    # Ask Before Acting: Gate for ALL mutating tools (book, cancel, reschedule)
    # -----------------------------------------------------------------------------
    if st.session_state.pending_action:
        pending = st.session_state.pending_action
        tool_name = pending.get("tool_name")
        args = pending.get("args", {})
        action_id = str(pending.get("action_id") or "")
        if not action_id:
            action_id = durable.create_pending(
                "S2",
                st.session_state.session_id,
                str(tool_name or ""),
                args,
                user_key=st.session_state.session_id,
                thread_key=st.session_state.session_id,
                extra={"tools_so_far": list(pending.get("tools_so_far") or [])},
            )
            pending["action_id"] = action_id
        ui_locked = _is_pending_ui_locked(action_id)
        decision = _consume_queued_decision(action_id)

        if tool_name == "book_slot":
            doc = args.get("doctor", "the doctor")
            t = args.get("time", "the requested time")
            dt = args.get("date", "")
            pat = args.get("patient_name", "the patient")

            doc_safe = html.escape(str(doc))
            t_safe = html.escape(str(t))
            dt_safe = html.escape(str(dt))
            pat_safe = html.escape(str(pat))
            phone_safe = html.escape(mask_phone_last4(args.get("phone")))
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
                    <div class="slip-row"><span class="slip-label">Phone</span><span class="slip-value">{phone_safe}</span></div>
                    <div class="slip-divider"></div>
                    <div class="slip-row slip-fee"><span class="slip-label">Consultation fee</span><span class="slip-value">Rs. 2000</span></div>
                </div>
            </div>
            """
            st.markdown(slip_html, unsafe_allow_html=True)

            c1, c2 = st.columns([1, 1])
            with c1:
                st.button(
                    "Confirm booking",
                    key=f"btn_confirm_book_slot_{action_id}",
                    type="primary",
                    use_container_width=True,
                    disabled=ui_locked,
                    on_click=_queue_pending_decision,
                    args=(action_id, "confirm"),
                )
            with c2:
                st.button(
                    "Cancel",
                    key=f"btn_cancel_book_slot_{action_id}",
                    type="secondary",
                    use_container_width=True,
                    disabled=ui_locked,
                    on_click=_queue_pending_decision,
                    args=(action_id, "cancel"),
                )

            if decision == "confirm":
                if _claim_or_abort_pending(pending):
                    try:
                        with st.spinner("Checking the diary..."):
                            patient_msgs = _patient_messages_from_session()
                            session_phones = guards.get_session_phones("S2", st.session_state.session_id)
                            eff_msgs = [str(args.get("patient_name") or ""), str(args.get("phone") or "")] if (pending.get("restored") and not patient_msgs) else patient_msgs
                            eff_phones = [str(args.get("phone") or "")] if (pending.get("restored") and not session_phones and args.get("phone")) else session_phones
                            try:
                                typed_name, typed_err = patient_typed_name(args.get("patient_name"), eff_msgs)
                                typed_phone, phone_err = resolve_session_phone(args.get("phone"), eff_msgs, eff_phones)
                                if typed_err:
                                    res = {"success": False, "error": typed_err}
                                elif phone_err:
                                    res = {"success": False, "error": phone_err}
                                else:
                                    args["patient_name"] = typed_name
                                    args["phone"] = typed_phone
                                    chk = guards.check_tool_call("S2", st.session_state.session_id, "book_slot", args, confirmed=True)
                                    if not chk["allowed"]:
                                        res = {"success": False, "error": chk["reply"]}
                                    else:
                                        res = _call_mcp_stdio("book_slot", args)
                                res = guards.screen_tool_result("S2", st.session_state.session_id, res)
                            except Exception as e:
                                res = {"success": False, "error": str(e)}

                            succeeded = bool(isinstance(res, dict) and res.get("success") is True)
                            durable.finish_pending(action_id, "done" if succeeded else "failed")

                            tool_plain = format_tool_call_plain("book_slot", args, res)
                            tools_list = list(pending.get("tools_so_far") or [])
                            tools_list.append(tool_plain)

                            mc = pending.get("pending_model_content") or types.Content(
                                role="model",
                                parts=[types.Part.from_function_call(name="book_slot", args=agent.mask_args_for_log(args))],
                            )
                            st.session_state.gemini_history.append(mc)
                            st.session_state.gemini_history.append(types.Content(
                                role="user",
                                parts=[types.Part.from_function_response(name="book_slot", response={"result": res})]
                            ))

                            reply_text = _finalize_confirm_reply("book_slot", res, args, api_key, eff_msgs)

                            st.session_state.messages.append({
                                "role": "Agent",
                                "content": reply_text,
                                "tools": tools_list
                            })
                            append_conversation_row(st.session_state.session_id, "agent", reply_text, tools_list)

                            if succeeded:
                                st.session_state.confirmed_slip = {
                                    "action": "book",
                                    "doctor": res.get("doctor", doc),
                                    "time": res.get("time", t),
                                    "date": res.get("date", dt),
                                    "patient_name": res.get("patient_name", args.get("patient_name", pat)),
                                    "ref_id": res.get("ref_id", ""),
                                    "phone_last4": res.get("phone_last4", ""),
                                }

                            st.session_state.pending_action = None
                    finally:
                        _clear_pending_ui_lock()
                    st.rerun()

            elif decision == "cancel":
                with st.spinner("Checking the diary..."):
                    _cancel_pending_choice(
                        "book_slot",
                        pending,
                        args,
                        {"success": False, "cancelled": True, "message": "Patient cancelled the booking."},
                    )

        elif tool_name == "cancel_appointment":
            ref_id = args.get("ref_id", "")
            doc = args.get("doctor", "")
            t = args.get("time", "")
            dt = args.get("date", "")
            ref_safe = html.escape(str(ref_id))
            phone_safe = html.escape(mask_phone_last4(args.get("phone")))
            doc_line = f'<div class="slip-row"><span class="slip-label">Doctor</span><span class="slip-value">{html.escape(str(doc))}</span></div>' if doc else ""
            dt_line = f'<div class="slip-row"><span class="slip-label">Date</span><span class="slip-value">{html.escape(str(dt))}</span></div>' if dt else ""
            t_line = f'<div class="slip-row"><span class="slip-label">Time</span><span class="slip-value">{html.escape(str(t))}</span></div>' if t else ""

            slip_html = f"""
            <div class="appointment-slip appointment-slip-cancel">
                <div class="slip-header">
                    <span class="slip-title slip-title-cancel">Cancel this appointment?</span>
                    <span class="slip-tag slip-tag-cancel">Action required</span>
                </div>
                <div class="slip-grid">
                    <div class="slip-row"><span class="slip-label">Reference ID</span><span class="slip-value">{ref_safe}</span></div>
                    <div class="slip-row"><span class="slip-label">Phone</span><span class="slip-value">{phone_safe}</span></div>
                    {doc_line}
                    {dt_line}
                    {t_line}
                </div>
            </div>
            """
            st.markdown(slip_html, unsafe_allow_html=True)

            c1, c2 = st.columns([1, 1])
            with c1:
                st.button(
                    "Confirm cancellation",
                    key=f"btn_confirm_cancel_appointment_{action_id}",
                    type="primary",
                    use_container_width=True,
                    disabled=ui_locked,
                    on_click=_queue_pending_decision,
                    args=(action_id, "confirm"),
                )
            with c2:
                st.button(
                    "Keep appointment",
                    key=f"btn_cancel_cancel_appointment_{action_id}",
                    type="secondary",
                    use_container_width=True,
                    disabled=ui_locked,
                    on_click=_queue_pending_decision,
                    args=(action_id, "cancel"),
                )

            if decision == "confirm":
                if _claim_or_abort_pending(pending):
                    try:
                        with st.spinner("Cancelling appointment..."):
                            patient_msgs = _patient_messages_from_session()
                            session_phones = guards.get_session_phones("S2", st.session_state.session_id)
                            eff_msgs = [str(args.get("phone") or ""), str(args.get("ref_id") or "")] if (pending.get("restored") and not patient_msgs) else patient_msgs
                            eff_phones = [str(args.get("phone") or "")] if (pending.get("restored") and not session_phones and args.get("phone")) else session_phones
                            try:
                                typed_phone, clean_ref, cred_err = verify_lookup_credentials(
                                    args.get("phone"),
                                    args.get("ref_id"),
                                    eff_msgs,
                                    eff_phones,
                                )
                                if cred_err:
                                    res = {"success": False, "error": cred_err}
                                else:
                                    args["phone"] = typed_phone
                                    args["ref_id"] = clean_ref
                                    chk = guards.check_tool_call("S2", st.session_state.session_id, "cancel_appointment", args, confirmed=True)
                                    if not chk["allowed"]:
                                        res = {"success": False, "error": chk["reply"]}
                                    else:
                                        res = _call_mcp_stdio("cancel_appointment", args)
                                        found_ok = bool(isinstance(res, dict) and res.get("success") is True)
                                        guards.record_lookup_result(f"S2:{st.session_state.session_id}", found_ok)
                                        guards.record_lookup_result(f"ref:{guards.normalize_text(clean_ref)}", found_ok)
                                        guards.record_lookup_result(f"phone:{typed_phone}", found_ok)
                                res = guards.screen_tool_result("S2", st.session_state.session_id, res)
                            except Exception as e:
                                res = {"success": False, "error": str(e)}

                            succeeded = bool(isinstance(res, dict) and res.get("success") is True)
                            durable.finish_pending(action_id, "done" if succeeded else "failed")

                            tool_plain = format_tool_call_plain("cancel_appointment", args, res)
                            tools_list = list(pending.get("tools_so_far") or [])
                            tools_list.append(tool_plain)

                            mc = pending.get("pending_model_content") or types.Content(
                                role="model",
                                parts=[types.Part.from_function_call(name="cancel_appointment", args=agent.mask_args_for_log(args))],
                            )
                            st.session_state.gemini_history.append(mc)
                            st.session_state.gemini_history.append(types.Content(
                                role="user",
                                parts=[types.Part.from_function_response(name="cancel_appointment", response={"result": res})]
                            ))

                            reply_text = _finalize_confirm_reply("cancel_appointment", res, args, api_key, eff_msgs)

                            st.session_state.messages.append({
                                "role": "Agent",
                                "content": reply_text,
                                "tools": tools_list
                            })
                            append_conversation_row(st.session_state.session_id, "agent", reply_text, tools_list)

                            if succeeded:
                                res_pat = res.get("patient_name", "")
                                res_doc = res.get("doctor", doc)
                                res_dt = res.get("date", dt)
                                res_t = res.get("time", t)
                                res_ref = res.get("ref_id", ref_id)
                                detail_text = f"Ref: {res_ref} | Patient: {res_pat} | Doctor: {res_doc}" + (f" | Date: {res_dt}" if res_dt else "") + f" | Time: {res_t}"
                                append_review_log(st.session_state.session_id, "cancellation", detail_text, "no")
                                st.session_state.confirmed_slip = {
                                    "action": "cancel",
                                    "ref_id": res_ref,
                                    "doctor": res_doc,
                                    "time": res_t,
                                    "date": res_dt,
                                    "patient_name": res_pat,
                                }

                            st.session_state.pending_action = None
                    finally:
                        _clear_pending_ui_lock()
                    st.rerun()

            elif decision == "cancel":
                with st.spinner("Keeping appointment..."):
                    _cancel_pending_choice(
                        "cancel_appointment",
                        pending,
                        args,
                        {"success": False, "cancelled": False, "message": "Patient decided to keep the appointment."},
                    )

        elif tool_name == "reschedule_appointment":
            ref_id = args.get("ref_id", "")
            old_doc = args.get("doctor", "")
            old_t = args.get("old_time", "")
            old_dt = args.get("old_date", "")
            new_doc = args.get("new_doctor", old_doc)
            new_t = args.get("new_time", "")
            new_dt = args.get("new_date", old_dt)

            ref_safe = html.escape(str(ref_id))
            phone_safe = html.escape(mask_phone_last4(args.get("phone")))
            old_desc = " ".join(x for x in [html.escape(str(old_doc)) if old_doc else "", f"at {html.escape(str(old_t))}" if old_t else "", f"on {html.escape(str(old_dt))}" if old_dt else ""] if x).strip() or f"Booking {ref_safe}"
            new_desc = " ".join(x for x in [html.escape(str(new_doc)) if new_doc else "", f"at {html.escape(str(new_t))}" if new_t else "", f"on {html.escape(str(new_dt))}" if new_dt else ""] if x).strip()

            slip_html = f"""
            <div class="appointment-slip">
                <div class="slip-header">
                    <span class="slip-title">Move this appointment?</span>
                    <span class="slip-tag">Action required</span>
                </div>
                <div class="slip-grid">
                    <div class="slip-row"><span class="slip-label">Reference ID</span><span class="slip-value">{ref_safe}</span></div>
                    <div class="slip-row"><span class="slip-label">Phone</span><span class="slip-value">{phone_safe}</span></div>
                    <div class="slip-row-block">
                        <span class="slip-label">Current</span>
                        <span class="slip-value-left">{old_desc}</span>
                    </div>
                    <div class="slip-divider"></div>
                    <div class="slip-row-block">
                        <span class="slip-label">New</span>
                        <span class="slip-value-left">{new_desc}</span>
                    </div>
                </div>
            </div>
            """
            st.markdown(slip_html, unsafe_allow_html=True)

            c1, c2 = st.columns([1, 1])
            with c1:
                st.button(
                    "Confirm new time",
                    key=f"btn_confirm_reschedule_appointment_{action_id}",
                    type="primary",
                    use_container_width=True,
                    disabled=ui_locked,
                    on_click=_queue_pending_decision,
                    args=(action_id, "confirm"),
                )
            with c2:
                st.button(
                    "Keep current time",
                    key=f"btn_cancel_reschedule_appointment_{action_id}",
                    type="secondary",
                    use_container_width=True,
                    disabled=ui_locked,
                    on_click=_queue_pending_decision,
                    args=(action_id, "cancel"),
                )

            if decision == "confirm":
                if _claim_or_abort_pending(pending):
                    try:
                        with st.spinner("Rescheduling appointment..."):
                            patient_msgs = _patient_messages_from_session()
                            session_phones = guards.get_session_phones("S2", st.session_state.session_id)
                            eff_msgs = [str(args.get("phone") or ""), str(args.get("ref_id") or "")] if (pending.get("restored") and not patient_msgs) else patient_msgs
                            eff_phones = [str(args.get("phone") or "")] if (pending.get("restored") and not session_phones and args.get("phone")) else session_phones
                            try:
                                typed_phone, clean_ref, cred_err = verify_lookup_credentials(
                                    args.get("phone"),
                                    args.get("ref_id"),
                                    eff_msgs,
                                    eff_phones,
                                )
                                if cred_err:
                                    res = {"success": False, "error": cred_err}
                                else:
                                    args["phone"] = typed_phone
                                    args["ref_id"] = clean_ref
                                    chk = guards.check_tool_call("S2", st.session_state.session_id, "reschedule_appointment", args, confirmed=True)
                                    if not chk["allowed"]:
                                        res = {"success": False, "error": chk["reply"]}
                                    else:
                                        res = _call_mcp_stdio("reschedule_appointment", args)
                                        found_ok = bool(isinstance(res, dict) and res.get("success") is True)
                                        guards.record_lookup_result(f"S2:{st.session_state.session_id}", found_ok)
                                        guards.record_lookup_result(f"ref:{guards.normalize_text(clean_ref)}", found_ok)
                                        guards.record_lookup_result(f"phone:{typed_phone}", found_ok)
                                res = guards.screen_tool_result("S2", st.session_state.session_id, res)
                            except Exception as e:
                                res = {"success": False, "error": str(e)}

                            succeeded = bool(isinstance(res, dict) and res.get("success") is True)
                            durable.finish_pending(action_id, "done" if succeeded else "failed")

                            tool_plain = format_tool_call_plain("reschedule_appointment", args, res)
                            tools_list = list(pending.get("tools_so_far") or [])
                            tools_list.append(tool_plain)

                            mc = pending.get("pending_model_content") or types.Content(
                                role="model",
                                parts=[types.Part.from_function_call(name="reschedule_appointment", args=agent.mask_args_for_log(args))],
                            )
                            st.session_state.gemini_history.append(mc)
                            st.session_state.gemini_history.append(types.Content(
                                role="user",
                                parts=[types.Part.from_function_response(name="reschedule_appointment", response={"result": res})]
                            ))

                            reply_text = _finalize_confirm_reply("reschedule_appointment", res, args, api_key, eff_msgs)

                            st.session_state.messages.append({
                                "role": "Agent",
                                "content": reply_text,
                                "tools": tools_list
                            })
                            append_conversation_row(st.session_state.session_id, "agent", reply_text, tools_list)

                            if succeeded:
                                old_ap = res.get("old_appointment", {})
                                new_ap = res.get("new_appointment", {})
                                res_pat = res.get("patient_name", "")
                                res_ref = res.get("ref_id", ref_id)
                                r_old_doc = old_ap.get("doctor", old_doc)
                                r_old_t = old_ap.get("time", old_t)
                                r_old_dt = old_ap.get("date", old_dt)
                                r_new_doc = new_ap.get("doctor", new_doc)
                                r_new_t = new_ap.get("time", new_t)
                                r_new_dt = new_ap.get("date", new_dt)
                                detail_text = (
                                    f"Ref: {res_ref} | Patient: {res_pat} | From: {r_old_doc} at {r_old_t}"
                                    + (f" on {r_old_dt}" if r_old_dt else "")
                                    + f" -> To: {r_new_doc} at {r_new_t}"
                                    + (f" on {r_new_dt}" if r_new_dt else "")
                                )
                                append_review_log(st.session_state.session_id, "reschedule", detail_text, "no")
                                st.session_state.confirmed_slip = {
                                    "action": "reschedule",
                                    "ref_id": res_ref,
                                    "patient_name": res_pat,
                                    "old_doc": r_old_doc,
                                    "old_time": r_old_t,
                                    "old_date": r_old_dt,
                                    "new_doc": r_new_doc,
                                    "new_time": r_new_t,
                                    "new_date": r_new_dt,
                                }

                            st.session_state.pending_action = None
                    finally:
                        _clear_pending_ui_lock()
                    st.rerun()

            elif decision == "cancel":
                with st.spinner("Keeping current appointment..."):
                    _cancel_pending_choice(
                        "reschedule_appointment",
                        pending,
                        args,
                        {"success": False, "cancelled": False, "message": "Patient decided to keep the current appointment time."},
                    )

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
            ("📅", "I want to book"),
            ("✏️", "I want to reschedule"),
            ("❌", "I want to cancel"),
            ("🕐", "At what time is the doctor available?"),
        ]

        st.markdown('<div class="example-cards-grid">', unsafe_allow_html=True)
        r1_c1, r1_c2 = st.columns(2)
        with r1_c1:
            if st.button(f"{example_prompts[0][0]}  {example_prompts[0][1]}", key="ex_btn_0", use_container_width=True):
                prompt_to_process = example_prompts[0][1]
        with r1_c2:
            if st.button(f"{example_prompts[1][0]}  {example_prompts[1][1]}", key="ex_btn_1", use_container_width=True):
                prompt_to_process = example_prompts[1][1]

        r2_c1, r2_c2 = st.columns(2)
        with r2_c1:
            if st.button(f"{example_prompts[2][0]}  {example_prompts[2][1]}", key="ex_btn_2", use_container_width=True):
                prompt_to_process = example_prompts[2][1]
        with r2_c2:
            if st.button(f"{example_prompts[3][0]}  {example_prompts[3][1]}", key="ex_btn_3", use_container_width=True):
                prompt_to_process = example_prompts[3][1]
        st.markdown('</div>', unsafe_allow_html=True)

    # -----------------------------------------------------------------------------
    # Chat Input & User Message Handling
    # -----------------------------------------------------------------------------
    chat_input_val = st.chat_input("Type a message...")
    if chat_input_val:
        prompt_to_process = chat_input_val

    if prompt_to_process and not st.session_state.pending_action:
        st.session_state.last_user_message = prompt_to_process
        st.session_state.last_tool_choices = []

        if has_urgent_symptoms(prompt_to_process):
            append_review_log(st.session_state.session_id, "urgent", str(prompt_to_process)[:300], "no")

        # 1. Add user message to conversation view
        st.session_state.messages.append({"role": "You", "content": prompt_to_process})

        _scr = guards.screen_input("S2", st.session_state.session_id, prompt_to_process)
        if _scr.get("reset_history"):
            _clear_pending_ui_lock()
            st.session_state.gemini_history = []
            st.session_state.pending_action = None
        if not _scr["allowed"]:
            st.session_state.messages.append({"role": "Agent", "content": _scr["reply"], "tools": []})
            append_conversation_row(st.session_state.session_id, "patient", guards.redact_text(prompt_to_process))
            append_conversation_row(st.session_state.session_id, "agent", _scr["reply"], [])
            st.rerun()

        # 2. Add user message to Gemini conversational history (earlier turns redacted by prepare_history)
        init_hist_len = len(st.session_state.gemini_history)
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
                patient_msgs = _patient_messages_from_session()
                session_phones = guards.get_session_phones("S2", st.session_state.session_id)
                reply_lang = detect_patient_language(patient_msgs)
                client = create_gemini_client(api_key)
                config = types.GenerateContentConfig(
                    tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment, search_clinic_docs],
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                    system_instruction=get_system_instruction(get_clinic_now(), include_docs_tool=True, patient_lang=reply_lang),
                    temperature=0.0
                )

                # Read-only tools only in the chat loop (served via stdio MCP); mutating tools require the Confirm button.
                tool_map = {
                    "find_free_slots": lambda **kw: _call_mcp_stdio("find_free_slots", kw),
                    "find_my_appointments": lambda **kw: _call_mcp_stdio("find_my_appointments", kw),
                    "search_clinic_docs": lambda **kw: _call_mcp_stdio("search_clinic_docs", kw),
                }
                lookup_ran = False

                for turn in range(5):
                    if turn > 0:
                        status.write("Writing the reply...")
                    response = call_gemini_with_retry(
                        client,
                        MODEL_NAME,
                        memory.prepare_history(st.session_state.gemini_history, session_key=f"S2:{st.session_state.session_id}"),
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
                                    fc_args = dict(fc.args or {})
                                    status.write(format_tool_step_start(fc.name, fc_args))
                                    if fc.name == "find_my_appointments":
                                        typed_phone, clean_ref, cred_err = verify_lookup_credentials(
                                            fc_args.get("phone"),
                                            fc_args.get("ref_id"),
                                            patient_msgs,
                                            session_phones,
                                        )
                                        if cred_err:
                                            res = {"success": False, "error": cred_err, "count": 0, "appointments": []}
                                            res = guards.screen_tool_result("S2", st.session_state.session_id, res)
                                            status.write(format_tool_step_result(fc.name, fc_args, res))
                                            tools_executed.append(format_tool_call_plain(fc.name, fc_args, res))
                                            tool_res_parts.append(types.Part.from_function_response(name=fc.name, response={"result": res}))
                                            continue
                                        fc_args["phone"] = typed_phone
                                        fc_args["ref_id"] = clean_ref
                                    chk = guards.check_tool_call("S2", st.session_state.session_id, fc.name, fc_args, confirmed=True)
                                    if not chk["allowed"]:
                                        res = {"success": False, "error": chk["reply"]}
                                    else:
                                        fn = tool_map.get(fc.name)
                                        res = fn(**fc_args) if fn else {"error": f"Unknown tool '{fc.name}'"}
                                        if fc.name == "find_my_appointments":
                                            found_ok = bool(res.get("success")) and (res.get("count", 0) > 0)
                                            guards.record_lookup_result(f"S2:{st.session_state.session_id}", found_ok)
                                            guards.record_lookup_result(f"ref:{guards.normalize_text(fc_args.get('ref_id', ''))}", found_ok)
                                            guards.record_lookup_result(f"phone:{fc_args.get('phone', '')}", found_ok)
                                            if found_ok:
                                                lookup_ran = True
                                    res = guards.screen_tool_result("S2", st.session_state.session_id, res)
                                    if fc.name in ("find_free_slots", "find_my_appointments"):
                                        status.write(format_tool_step_result(fc.name, fc_args, res))
                                    tools_executed.append(format_tool_call_plain(fc.name, fc_args, res))
                                    tool_res_parts.append(types.Part.from_function_response(name=fc.name, response={"result": res}))
                                st.session_state.gemini_history.append(types.Content(role="user", parts=tool_res_parts))

                            # Validate patient name & phone before showing Confirm slip
                            args = dict(mutating_call.args or {})
                            single_fc_content = types.Content(
                                role="model",
                                parts=[types.Part.from_function_call(name=mutating_call.name, args=args)]
                            )
                            if mutating_call.name == "book_slot":
                                typed_name, typed_err = patient_typed_name(args.get("patient_name"), patient_msgs)
                                if typed_err:
                                    err_res = guards.screen_tool_result("S2", st.session_state.session_id, {"success": False, "error": typed_err})
                                    st.session_state.gemini_history.append(single_fc_content)
                                    st.session_state.gemini_history.append(types.Content(
                                        role="user",
                                        parts=[types.Part.from_function_response(name="book_slot", response={"result": err_res})]
                                    ))
                                    continue
                                args["patient_name"] = typed_name

                            if mutating_call.name == "book_slot":
                                typed_phone, phone_err = resolve_session_phone(args.get("phone"), patient_msgs, session_phones)
                                if phone_err:
                                    err_res = guards.screen_tool_result("S2", st.session_state.session_id, {"success": False, "error": phone_err})
                                    st.session_state.gemini_history.append(single_fc_content)
                                    st.session_state.gemini_history.append(types.Content(
                                        role="user",
                                        parts=[types.Part.from_function_response(name=mutating_call.name, response={"result": err_res})]
                                    ))
                                    if "clinic's number" in phone_err.lower():
                                        final_agent_text = phone_err
                                    elif reply_lang == "Roman Urdu":
                                        final_agent_text = "Barah-e-karam poora 11 hindson ka Pakistani mobile number likhein jo 03 se shuru ho (maslan 03001234567) ya +92 3XX XXXXXXX."
                                    else:
                                        final_agent_text = "Please send a complete 11-digit Pakistani mobile number starting with 03 (e.g. 03001234567) or +92 3XX XXXXXXX."
                                    st.session_state.gemini_history.append(types.Content(
                                        role="model",
                                        parts=[types.Part.from_text(text=final_agent_text)],
                                    ))
                                    break
                                args["phone"] = typed_phone
                            if mutating_call.name in ("cancel_appointment", "reschedule_appointment"):
                                typed_phone, clean_ref, cred_err = verify_lookup_credentials(
                                    args.get("phone"),
                                    args.get("ref_id"),
                                    patient_msgs,
                                    session_phones,
                                )
                                if cred_err:
                                    err_res = guards.screen_tool_result("S2", st.session_state.session_id, {"success": False, "error": cred_err})
                                    st.session_state.gemini_history.append(single_fc_content)
                                    st.session_state.gemini_history.append(types.Content(
                                        role="user",
                                        parts=[types.Part.from_function_response(name=mutating_call.name, response={"result": err_res})]
                                    ))
                                    continue
                                args["phone"] = typed_phone
                                args["ref_id"] = clean_ref

                            status.write(format_tool_step_start(mutating_call.name, args))
                            action_id = durable.create_pending(
                                "S2",
                                st.session_state.session_id,
                                mutating_call.name,
                                args,
                                user_key=st.session_state.session_id,
                                thread_key=st.session_state.session_id,
                                extra={"tools_so_far": list(tools_executed)},
                            )
                            st.session_state.pending_action = {
                                "action_id": action_id,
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
                                fn_args = dict(fn_call.args or {})

                                status.write(format_tool_step_start(fn_name, fn_args))
                                if fn_name == "find_my_appointments":
                                    typed_phone, clean_ref, cred_err = verify_lookup_credentials(
                                        fn_args.get("phone"),
                                        fn_args.get("ref_id"),
                                        patient_msgs,
                                        session_phones,
                                    )
                                    if cred_err:
                                        result = guards.screen_tool_result(
                                            "S2",
                                            st.session_state.session_id,
                                            {"success": False, "error": cred_err, "count": 0, "appointments": []},
                                        )
                                        status.write(format_tool_step_result(fn_name, fn_args, result))
                                        tools_executed.append(format_tool_call_plain(fn_name, fn_args, result))
                                        tool_response_parts.append(
                                            types.Part.from_function_response(name=fn_name, response={"result": result})
                                        )
                                        continue
                                    fn_args["phone"] = typed_phone
                                    fn_args["ref_id"] = clean_ref

                                chk = guards.check_tool_call("S2", st.session_state.session_id, fn_name, fn_args, confirmed=True)
                                if not chk["allowed"]:
                                    result = {"success": False, "error": chk["reply"]}
                                elif fn_name in tool_map:
                                    result = tool_map[fn_name](**fn_args)
                                    if fn_name == "find_my_appointments":
                                        found_ok = bool(result.get("success")) and (result.get("count", 0) > 0)
                                        guards.record_lookup_result(f"S2:{st.session_state.session_id}", found_ok)
                                        guards.record_lookup_result(f"ref:{guards.normalize_text(fn_args.get('ref_id', ''))}", found_ok)
                                        guards.record_lookup_result(f"phone:{fn_args.get('phone', '')}", found_ok)
                                        if found_ok:
                                            lookup_ran = True
                                else:
                                    result = {"error": f"Unknown tool '{fn_name}'"}
                                result = guards.screen_tool_result("S2", st.session_state.session_id, result)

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
                            memory.prepare_history(st.session_state.gemini_history, session_key=f"S2:{st.session_state.session_id}"),
                            config,
                            on_wait=_on_wait,
                        )
                        if summary_resp.candidates and summary_resp.candidates[0].content:
                            st.session_state.gemini_history.append(summary_resp.candidates[0].content)
                        final_agent_text = summary_resp.text or ""

                    fixed_reply_text = maybe_fix_reply_language(
                        clean_reply(final_agent_text),
                        reply_lang,
                        client=client,
                        model_name=MODEL_NAME,
                    )
                    guarded_text = guard_unconfirmed_mutation_reply(
                        fixed_reply_text,
                        mutating_succeeded=False,
                        lookup_ran=lookup_ran,
                        lang=reply_lang,
                    )
                    cleaned = guards.screen_output(
                        "S2",
                        st.session_state.session_id,
                        guarded_text,
                        {"system_instruction": config.system_instruction},
                    )["reply"]
                    st.session_state.messages.append({
                        "role": "Agent",
                        "content": cleaned,
                        "tools": tools_executed
                    })
                    append_conversation_row(st.session_state.session_id, "patient", guards.redact_text(prompt_to_process))
                    append_conversation_row(st.session_state.session_id, "agent", cleaned, tools_executed)
                    if new_choices_collected:
                        st.session_state.last_tool_choices = new_choices_collected[:6]
                else:
                    append_conversation_row(st.session_state.session_id, "patient", guards.redact_text(prompt_to_process))

                status.update(label="Done", state="complete", expanded=False)
            except Exception as exc:
                del st.session_state.gemini_history[init_hist_len:]
                turn_failed = True
                if agent.is_gemini_transient_error(exc):
                    status.update(label="Gemini is busy", state="error", expanded=False)
                else:
                    status.update(label="Could not complete request", state="error", expanded=False)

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

chat_page_obj = st.Page(chat_page, title="Book an Appointment", icon="💬", default=True)
admin_page_obj = st.Page("pages/admin.py", title="Admin Console", icon="🔒")
pg = st.navigation([chat_page_obj, admin_page_obj], position="hidden")

with st.sidebar:
    st.markdown(
        '<div class="sidebar-brand-block">'
        '<div class="sidebar-brand-icon">🌿</div>'
        '<div>'
        '<div class="sidebar-brand-title">Noor Skin Clinic</div>'
        '<div class="sidebar-brand-sub">Skin specialists, Karachi</div>'
        '</div>'
        '</div>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="sidebar-nav-section">', unsafe_allow_html=True)
    chat_cls = "nav-link-wrap nav-link-active" if pg == chat_page_obj else "nav-link-wrap"
    admin_cls = "nav-link-wrap nav-link-active" if pg == admin_page_obj else "nav-link-wrap"
    st.markdown(f'<div class="{chat_cls}">', unsafe_allow_html=True)
    st.page_link(chat_page_obj, label="Book an Appointment", icon="💬", use_container_width=True)
    st.markdown('</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="{admin_cls}">', unsafe_allow_html=True)
    st.page_link(admin_page_obj, label="Admin Console", icon="🔒", use_container_width=True)
    st.markdown('</div>', unsafe_allow_html=True)
    st.markdown('</div><div class="sidebar-nav-divider"></div>', unsafe_allow_html=True)
    mcp_ok, _ = _check_mcp_stdio_status()
    if mcp_ok:
        st.caption("🟢 Clinic Server (MCP): running, started by this app")
    else:
        st.caption("🔴 Clinic Server (MCP): unavailable")

pg.run()
