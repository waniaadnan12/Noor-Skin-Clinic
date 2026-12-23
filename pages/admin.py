import os
import sys
import csv
import html
import hmac
from datetime import timedelta
import pandas as pd
import guards
import streamlit as st
from dotenv import load_dotenv

# Ensure project root is on sys.path so agent and clinic_theme import cleanly
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

load_dotenv(os.path.join(ROOT_DIR, ".env"))

from clinic_theme import CUSTOM_CSS
import agent

# Apply shared green clinic theme and mark admin page for wider layout
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
st.markdown('<span class="admin-page-marker"></span>', unsafe_allow_html=True)

def render_empty_state(icon: str, title: str, subtitle: str) -> None:
    st.markdown(
        f'<div class="clinic-empty-card">'
        f'<div class="clinic-empty-icon">{icon}</div>'
        f'<div class="clinic-empty-title">{html.escape(title)}</div>'
        f'<div class="clinic-empty-sub">{html.escape(subtitle)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

# -----------------------------------------------------------------------------
# Passcode Gate (NOTHING from any data file may be read or shown before unlock)
# -----------------------------------------------------------------------------
def _get_configured_passcode() -> str:
    val = os.getenv("ADMIN_PASSCODE")
    if not val:
        try:
            val = st.secrets.get("ADMIN_PASSCODE")
        except Exception:
            val = None
    return str(val).strip() if val else ""

_expected_passcode = _get_configured_passcode()

if not _expected_passcode:
    st.warning("Set ADMIN_PASSCODE in .env to unlock the admin console.")
    st.stop()

if "admin_unlocked" not in st.session_state:
    st.session_state.admin_unlocked = False

if not st.session_state.admin_unlocked:
    st.markdown('<div class="clinic-header-title">Noor Skin Clinic Admin Console</div>', unsafe_allow_html=True)
    st.markdown('<div class="clinic-header-divider"></div>', unsafe_allow_html=True)
    with st.form("admin_unlock_form"):
        entered_passcode = st.text_input("Admin passcode", type="password", placeholder="Enter passcode")
        unlock_clicked = st.form_submit_button("Unlock", type="primary")
        if unlock_clicked:
            if hmac.compare_digest(
                str(entered_passcode).encode("utf-8"),
                _expected_passcode.encode("utf-8"),
            ):
                st.session_state.admin_unlocked = True
                st.rerun()
            else:
                st.error("Incorrect passcode. Please try again.")
    st.stop()

# -----------------------------------------------------------------------------
# Unlocked Admin Console Only Below This Point
# -----------------------------------------------------------------------------
CONVERSATIONS_FILE = os.path.join(agent.BASE_DIR, "conversations.csv")
REVIEW_LOG_FILE = os.path.join(agent.BASE_DIR, "review_log.csv")
SEEN_SESSIONS_FILE = os.path.join(agent.BASE_DIR, "seen_sessions.csv")
APPOINTMENTS_FILE = agent.APPOINTMENTS_FILE
SLOTS_FILE = agent.SLOTS_FILE
BLOCKED_SLOTS_FILE = agent.BLOCKED_SLOTS_FILE

if "selected_admin_session" not in st.session_state:
    st.session_state.selected_admin_session = None
if "admin_confirm_cancel_idx" not in st.session_state:
    st.session_state.admin_confirm_cancel_idx = None
if "schedule_warning_msg" not in st.session_state:
    st.session_state.schedule_warning_msg = ""
if "schedule_success_msg" not in st.session_state:
    st.session_state.schedule_success_msg = ""

with st.sidebar:
    st.markdown('<div class="fraunces-title" style="font-size: 1.25rem; margin-bottom: 0.75rem;">Admin Controls</div>', unsafe_allow_html=True)
    if st.button("Lock", key="btn_admin_lock", use_container_width=True):
        st.session_state.admin_unlocked = False
        st.session_state.selected_admin_session = None
        st.session_state.admin_confirm_cancel_idx = None
        st.rerun()

# -----------------------------------------------------------------------------
# CSV Helpers (gracefully handle missing or empty files)
# -----------------------------------------------------------------------------
def read_csv_rows(filepath: str) -> tuple[list[str], list[dict]]:
    if not filepath or not os.path.exists(filepath) or os.path.getsize(filepath) == 0:
        return [], []
    try:
        with open(filepath, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = list(reader.fieldnames or [])
            rows = list(reader)
            return fieldnames, rows
    except Exception:
        return [], []

def write_csv_rows(filepath: str, fieldnames: list[str], rows: list[dict]) -> tuple[bool, str]:
    try:
        with open(filepath, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return True, ""
    except PermissionError:
        return False, f"Permission denied: {os.path.basename(filepath)} is open in another program."
    except Exception as e:
        return False, str(e)

def mark_session_seen(session_id: str) -> None:
    _, seen_rows = read_csv_rows(SEEN_SESSIONS_FILE)
    if any((r.get("session_id") or "").strip() == session_id for r in seen_rows):
        return
    now_str = agent.get_clinic_now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        need_header = not os.path.exists(SEEN_SESSIONS_FILE) or os.path.getsize(SEEN_SESSIONS_FILE) == 0
        with open(SEEN_SESSIONS_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if need_header:
                writer.writerow(["session_id", "seen_at"])
            writer.writerow([session_id, now_str])
    except Exception:
        pass

def append_admin_review_log(kind: str, detail: str, reviewed: str = "yes") -> None:
    now_str = agent.get_clinic_now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        need_header = not os.path.exists(REVIEW_LOG_FILE) or os.path.getsize(REVIEW_LOG_FILE) == 0
        with open(REVIEW_LOG_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if need_header:
                writer.writerow(["timestamp", "session_id", "kind", "detail", "reviewed"])
            writer.writerow([now_str, "ADMIN", kind, detail, reviewed])
    except Exception:
        pass

def compute_free_slots_left_today(now_dt) -> int:
    if now_dt.weekday() == 6:
        return 0
    today_str = now_dt.strftime("%Y-%m-%d")
    now_mins = now_dt.hour * 60 + now_dt.minute

    _, appt_rows = read_csv_rows(APPOINTMENTS_FILE)
    use_dates = agent.has_date_column(APPOINTMENTS_FILE)
    booked_today = set()
    for r in appt_rows:
        if (r.get("status") or "booked").strip().lower() != "booked":
            continue
        if use_dates and (r.get("date") or "").strip() != today_str:
            continue
        doc = agent.normalize_doctor(r.get("doctor"))
        t = (r.get("time") or "").strip()
        if doc and t:
            booked_today.add((doc.lower(), t))

    blocked_all, blocked_pairs, _ = agent.load_blocked_slots(today_str)
    _, slot_rows = read_csv_rows(SLOTS_FILE)
    slots_status_mode = agent.slots_have_status(SLOTS_FILE)

    free_total = 0
    if slot_rows:
        for r in slot_rows:
            doc = agent.normalize_doctor(r.get("doctor")) or (r.get("doctor") or "").strip()
            t = (r.get("time") or "").strip()
            if not doc or t not in agent.SLOT_MINUTES:
                continue
            if doc.lower() in blocked_all or (doc.lower(), t) in blocked_pairs:
                continue
            if slots_status_mode:
                if (r.get("status") or "free").strip().lower() != "free":
                    continue
            elif (doc.lower(), t) in booked_today:
                continue
            if agent.SLOT_MINUTES[t] <= now_mins:
                continue
            free_total += 1
    else:
        for doc in agent.DOCTOR_NAMES:
            if doc.lower() in blocked_all:
                continue
            for t in agent.VALID_SLOTS:
                if (doc.lower(), t) in blocked_pairs or (doc.lower(), t) in booked_today:
                    continue
                if agent.SLOT_MINUTES[t] <= now_mins:
                    continue
                free_total += 1
    return free_total

# -----------------------------------------------------------------------------
# Header & 6 Stat Cards
# -----------------------------------------------------------------------------
now_karachi = agent.get_clinic_now()
today_date = now_karachi.date()
today_str = today_date.strftime("%Y-%m-%d")

with st.container():
    st.markdown('<span class="clinic-header-marker"></span>', unsafe_allow_html=True)
    st.markdown(
        f'<div style="display:flex;align-items:center;justify-content:space-between;gap:0.75rem;flex-wrap:wrap;">'
        f'<div class="clinic-header-title">Noor Skin Clinic Admin Console</div>'
        f'<span class="admin-live-pill"><span class="status-dot status-dot-open"></span> Live</span>'
        f'</div>'
        f'<div class="clinic-header-meta">'
        f'<span class="clinic-header-sub">Today: {html.escape(now_karachi.strftime("%A"))}, {html.escape(today_str)}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

_, conv_rows = read_csv_rows(CONVERSATIONS_FILE)
_, seen_rows = read_csv_rows(SEEN_SESSIONS_FILE)
_, review_rows = read_csv_rows(REVIEW_LOG_FILE)
_, appt_rows = read_csv_rows(APPOINTMENTS_FILE)
_, blocked_rows = read_csv_rows(BLOCKED_SLOTS_FILE)

seen_ids = {(r.get("session_id") or "").strip() for r in seen_rows if (r.get("session_id") or "").strip()}
conv_session_ids = {(r.get("session_id") or "").strip() for r in conv_rows if (r.get("session_id") or "").strip()}

stat_new_chats = len(conv_session_ids - seen_ids)
stat_awaiting_review = sum(1 for r in review_rows if (r.get("reviewed") or "").strip().lower() == "no")
stat_cancellations_today = sum(
    1 for r in review_rows
    if (r.get("timestamp") or "").strip().startswith(today_str)
    and (r.get("kind") or "").strip().lower() in ("cancellation", "admin_cancellation")
)
stat_booked_today = sum(
    1 for r in appt_rows
    if (r.get("date") or "").strip() == today_str
    and (r.get("status") or "booked").strip().lower() == "booked"
)
stat_free_today = compute_free_slots_left_today(now_karachi)
stat_blocked_future = 0
for r in blocked_rows:
    b_date = (r.get("date") or "").strip()
    b_time = (r.get("time") or "").strip()
    if b_date >= today_str:
        stat_blocked_future += len(agent.VALID_SLOTS) if b_time.upper() == "ALL" else 1

_open_urgent = guards.count_open_urgent()
if _open_urgent > 0:
    _b_col1, _b_col2 = st.columns([5, 1])
    with _b_col1:
        st.error(f"🚨 {_open_urgent} urgent patient(s) waiting for a call")
    with _b_col2:
        if st.button("Refresh", key="refresh_urgent_banner", use_container_width=True):
            st.rerun()

stats_items = [
    ("New chats", stat_new_chats, "💬", "admin-stat-blue"),
    ("Awaiting review", stat_awaiting_review, "⏳", "admin-stat-amber"),
    ("Cancellations today", stat_cancellations_today, "❌", "admin-stat-red"),
    ("Booked today", stat_booked_today, "📅", "admin-stat-green"),
    ("Free slots left today", stat_free_today, "🗓️", "admin-stat-green"),
    ("Slots blocked (future)", stat_blocked_future, "🚫", "admin-stat-grey"),
]

row1 = st.columns(3)
for col, (lbl, val, icon, cls) in zip(row1, stats_items[:3]):
    with col:
        st.markdown(
            f'<div class="admin-stat-card {cls}">'
            f'<div class="admin-stat-head"><span class="admin-stat-label">{html.escape(lbl)}</span><span class="admin-stat-icon">{icon}</span></div>'
            f'<div class="admin-stat-value">{val}</div></div>',
            unsafe_allow_html=True,
        )

row2 = st.columns(3)
for col, (lbl, val, icon, cls) in zip(row2, stats_items[3:]):
    with col:
        st.markdown(
            f'<div class="admin-stat-card {cls}">'
            f'<div class="admin-stat-head"><span class="admin-stat-label">{html.escape(lbl)}</span><span class="admin-stat-icon">{icon}</span></div>'
            f'<div class="admin-stat-value">{val}</div></div>',
            unsafe_allow_html=True,
        )

# -----------------------------------------------------------------------------
# Admin Tabs
# -----------------------------------------------------------------------------
tab_conv, tab_review, tab_appts, tab_sched = st.tabs([
    "Conversations",
    f"Review queue ({stat_awaiting_review})" if stat_awaiting_review > 0 else "Review queue",
    "Appointments",
    "Schedule control",
])

# --- TAB 1: CONVERSATIONS ---
with tab_conv:
    if not conv_rows:
        render_empty_state("💬", "No conversations logged yet.", "Patient and agent messages will appear here once chats begin.")
    else:
        sessions_map: dict[str, list[dict]] = {}
        for r in conv_rows:
            sid = (r.get("session_id") or "").strip()
            if not sid:
                continue
            sessions_map.setdefault(sid, []).append(r)

        if not sessions_map:
            render_empty_state("💬", "No conversations logged yet.", "Patient and agent messages will appear here once chats begin.")
        else:
            ordered_sessions = sorted(
                sessions_map.items(),
                key=lambda kv: (kv[1][-1].get("timestamp") or ""),
                reverse=True,
            )

            # Show opened transcript at top if one is selected
            selected_sid = st.session_state.selected_admin_session
            if selected_sid and selected_sid in sessions_map:
                h_c1, h_c2 = st.columns([4, 1])
                with h_c1:
                    st.markdown(f"### Transcript: `{selected_sid}`")
                with h_c2:
                    if st.button("Close", key="close_transcript_btn", use_container_width=True):
                        st.session_state.selected_admin_session = None
                        st.rerun()

                for msg in sessions_map[selected_sid]:
                    m_role = (msg.get("role") or "").strip().lower()
                    m_ts = (msg.get("timestamp") or "").strip()
                    m_text = msg.get("text") or ""
                    m_tools = (msg.get("tools") or "").strip()
                    label = "Patient" if m_role == "patient" else "Agent"
                    css_class = "admin-card"
                    tools_html = ""
                    if m_tools:
                        tool_lines = [t.strip() for t in m_tools.splitlines() if t.strip()]
                        tools_items = "".join(f"<li>{html.escape(tl)}</li>" for tl in tool_lines)
                        tools_html = f'<div style="margin-top:0.4rem;font-size:0.82rem;color:#5C7471;"><strong>Tools:</strong><ul style="margin:0.2rem 0 0 1.1rem;padding:0;">{tools_items}</ul></div>'

                    st.markdown(
                        f'<div class="{css_class}">'
                        f'<div style="display:flex;justify-content:space-between;font-size:0.8rem;color:#5C7471;margin-bottom:0.25rem;">'
                        f'<strong>{label}</strong><span>{html.escape(m_ts)}</span></div>'
                        f'<div style="color:#1D2B2E;white-space:pre-wrap;">{html.escape(m_text)}</div>'
                        f'{tools_html}</div>',
                        unsafe_allow_html=True,
                    )
                st.markdown('<div class="clinic-header-divider"></div>', unsafe_allow_html=True)

            for sid, msgs in ordered_sessions:
                first_patient = next(
                    ((m.get("text") or "").strip() for m in msgs if (m.get("role") or "").strip().lower() == "patient"),
                    "(no patient message)",
                )
                snippet = (first_patient[:90] + "...") if len(first_patient) > 90 else first_patient
                first_ts = (msgs[0].get("timestamp") or "").strip()
                msg_count = len(msgs)
                is_new = sid not in seen_ids
                badge_html = ' <span class="admin-badge-new">NEW</span>' if is_new else ""

                c_info, c_btn = st.columns([4.5, 1])
                with c_info:
                    st.markdown(
                        f'<div class="admin-card">'
                        f'<div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;">'
                        f'<span><strong>{html.escape(sid)}</strong>{badge_html}</span>'
                        f'<span style="font-size:0.8rem;color:#5C7471;">{html.escape(first_ts)} &bull; {msg_count} message{"s" if msg_count != 1 else ""}</span>'
                        f'</div>'
                        f'<div style="margin-top:0.25rem;color:#1D2B2E;font-size:0.9rem;">{html.escape(snippet)}</div>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                with c_btn:
                    if st.button("Open", key=f"open_sess_{sid}", use_container_width=True):
                        mark_session_seen(sid)
                        st.session_state.selected_admin_session = sid
                        st.rerun()

# --- TAB 2: REVIEW QUEUE ---
with tab_review:
    if not review_rows:
        render_empty_state("📋", "Nothing in the review queue yet.", "Urgent symptoms, cancellations, and reschedules will appear here.")
    else:
        show_reviewed = st.toggle("Show reviewed items", value=False, key="toggle_show_reviewed")

        indexed_reviews = list(enumerate(review_rows))
        if not show_reviewed:
            filtered_reviews = [(idx, r) for idx, r in indexed_reviews if (r.get("reviewed") or "").strip().lower() == "no"]
        else:
            filtered_reviews = indexed_reviews

        # Sort pending first, urgent highlighted at top of pending, newest timestamp first
        filtered_reviews.sort(
            key=lambda item: (
                0 if (item[1].get("reviewed") or "").strip().lower() == "no" else 1,
                0 if (item[1].get("kind") or "").strip().lower() == "urgent" else 1,
                item[1].get("timestamp") or "",
            ),
            reverse=False,
        )
        # Keep pending-first and urgent-first while reversing timestamp within ties
        pending_urgent = [it for it in filtered_reviews if (it[1].get("reviewed") or "").strip().lower() == "no" and (it[1].get("kind") or "").strip().lower() == "urgent"]
        pending_other = [it for it in filtered_reviews if (it[1].get("reviewed") or "").strip().lower() == "no" and (it[1].get("kind") or "").strip().lower() != "urgent"]
        done_items = [it for it in filtered_reviews if (it[1].get("reviewed") or "").strip().lower() != "no"]

        for group in (pending_urgent, pending_other, done_items):
            group.sort(key=lambda it: (it[1].get("timestamp") or ""), reverse=True)

        ordered_reviews = pending_urgent + pending_other + done_items

        if not ordered_reviews:
            render_empty_state("✅", "No pending items awaiting review.", "All flagged items have been reviewed.")
        else:
            rev_fieldnames = ["timestamp", "session_id", "kind", "detail", "reviewed"]
            for orig_idx, r in ordered_reviews:
                kind = (r.get("kind") or "").strip().lower()
                ts = (r.get("timestamp") or "").strip()
                sid = (r.get("session_id") or "").strip()
                detail = (r.get("detail") or "").strip()
                is_reviewed = (r.get("reviewed") or "").strip().lower() == "yes"

                card_cls = "admin-card admin-card-urgent" if kind == "urgent" else "admin-card"
                badge_cls = "admin-badge-urgent" if kind == "urgent" else "admin-badge-kind"
                kind_label = kind.replace("_", " ")

                _followups = guards.load_urgent_followups() if kind == "urgent" else []
                _fu_match = None
                _fu_idx = None
                for _i, _fu in enumerate(_followups):
                    if (_fu.get("session_id") or "").strip() == sid:
                        _fu_match = _fu
                        _fu_idx = _i

                _extra_html = ""
                if kind == "urgent":
                    if _fu_match:
                        _pname = html.escape((_fu_match.get("patient_name") or "").strip())
                        _pphone = (_fu_match.get("phone") or "").strip()
                        _fstatus = (_fu_match.get("status") or "open").strip().lower()
                        if _fstatus == "open" and _pphone:
                            _phone_html = f'{html.escape(_pphone)} (<a href="tel:{html.escape(_pphone)}">tel:{html.escape(_pphone)}</a>)'
                        else:
                            _phone_html = html.escape(_pphone)
                        _extra_html = f'<div style="margin-top:0.25rem;font-size:0.88rem;"><strong>Patient:</strong> {_pname} &bull; <strong>Phone:</strong> {_phone_html} ({html.escape(_fstatus)})</div>'
                    else:
                        _extra_html = '<div style="margin-top:0.25rem;font-size:0.88rem;color:#5C7471;">No contact details given</div>'

                c_body, c_act = st.columns([4.2, 1.1])
                with c_body:
                    status_tag = "Reviewed" if is_reviewed else "Pending"
                    st.markdown(
                        f'<div class="{card_cls}">'
                        f'<div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;">'
                        f'<span><span class="{badge_cls}">{html.escape(kind_label)}</span> '
                        f'<strong style="margin-left:0.35rem;">{html.escape(sid)}</strong></span>'
                        f'<span style="font-size:0.8rem;color:#5C7471;">{html.escape(ts)} &bull; {status_tag}</span>'
                        f'</div>'
                        f'<div style="margin-top:0.35rem;color:#1D2B2E;font-size:0.92rem;">{html.escape(detail)}</div>'
                        f'{_extra_html}'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                with c_act:
                    if kind == "urgent" and _fu_match and (_fu_match.get("status") or "").strip().lower() == "open":
                        if st.button("Mark contacted", key=f"mark_contacted_{orig_idx}", use_container_width=True):
                            guards.mark_contacted(_fu_idx)
                            review_rows[orig_idx]["reviewed"] = "yes"
                            write_csv_rows(REVIEW_LOG_FILE, rev_fieldnames, review_rows)
                            st.rerun()
                    if not is_reviewed:
                        if st.button("Mark reviewed", key=f"mark_rev_{orig_idx}", use_container_width=True):
                            review_rows[orig_idx]["reviewed"] = "yes"
                            ok, err = write_csv_rows(REVIEW_LOG_FILE, rev_fieldnames, review_rows)
                            if not ok:
                                st.error(err)
                            else:
                                st.rerun()

# --- TAB 3: APPOINTMENTS ---
with tab_appts:
    appt_fieldnames, appt_rows_full = read_csv_rows(APPOINTMENTS_FILE)
    if not appt_rows_full:
        render_empty_state("📅", "No appointments recorded yet.", "Booked and cancelled appointments will appear here.")
    else:
        f1, f2, f3, f4 = st.columns([1.2, 1, 1, 1.3])
        with f1:
            doc_filter = st.selectbox("Doctor", ["All"] + agent.DOCTOR_NAMES, key="adm_appt_doc_filter")
        with f2:
            status_filter = st.selectbox("Status", ["All", "booked", "cancelled"], key="adm_appt_status_filter")
        with f3:
            distinct_dates = sorted({(r.get("date") or "").strip() for r in appt_rows_full if (r.get("date") or "").strip()}, reverse=True)
            date_filter = st.selectbox("Date", ["All"] + distinct_dates, key="adm_appt_date_filter")
        with f4:
            name_search = st.text_input("Search patient, ref ID, or phone", placeholder="e.g. Ali or NSC-7K3Q", key="adm_appt_name_search").strip().lower()

        indexed_appts = list(enumerate(appt_rows_full))
        # Sort newest first
        indexed_appts.sort(key=lambda it: ((it[1].get("booked_at") or ""), it[0]), reverse=True)

        filtered_appts = []
        for orig_idx, r in indexed_appts:
            r_ref = (r.get("ref_id") or "").strip()
            r_pat = (r.get("patient_name") or "").strip()
            r_phone = (r.get("phone") or "").strip()
            r_doc = (r.get("doctor") or "").strip()
            r_dt = (r.get("date") or "").strip()
            r_t = (r.get("time") or "").strip()
            r_st = (r.get("status") or "booked").strip().lower()

            if doc_filter != "All" and r_doc.lower() != doc_filter.lower():
                continue
            if status_filter != "All" and r_st != status_filter.lower():
                continue
            if date_filter != "All" and r_dt != date_filter:
                continue
            if name_search and (
                name_search not in r_pat.lower()
                and name_search not in r_ref.lower()
                and name_search not in r_phone.lower()
            ):
                continue
            filtered_appts.append((orig_idx, r))

        if not filtered_appts:
            render_empty_state("🔍", "No appointments match the selected filters.", "Try clearing or adjusting your filters above.")
        else:
            table_data = [
                {
                    "ref_id": (r.get("ref_id") or "").strip(),
                    "patient_name": (r.get("patient_name") or "").strip(),
                    "phone": (r.get("phone") or "").strip(),
                    "doctor": (r.get("doctor") or "").strip(),
                    "date": (r.get("date") or "").strip(),
                    "time": (r.get("time") or "").strip(),
                    "status": (r.get("status") or "booked").strip().lower(),
                }
                for _, r in filtered_appts
            ]
            df_appts = pd.DataFrame(table_data)

            rows_html = []
            for row_item in table_data:
                st_val = row_item["status"]
                pill_cls = "status-pill-booked" if st_val == "booked" else "status-pill-cancelled"
                rows_html.append(
                    f"<tr>"
                    f"<td>{html.escape(row_item['ref_id'])}</td>"
                    f"<td>{html.escape(row_item['patient_name'])}</td>"
                    f"<td>{html.escape(row_item['phone'])}</td>"
                    f"<td>{html.escape(row_item['doctor'])}</td>"
                    f"<td>{html.escape(row_item['date'])}</td>"
                    f"<td>{html.escape(row_item['time'])}</td>"
                    f"<td><span class=\"{pill_cls}\">{html.escape(st_val)}</span></td>"
                    f"</tr>"
                )
            st.markdown(
                '<div class="clinic-table-wrap"><table class="clinic-table">'
                '<thead><tr><th>Ref ID</th><th>Patient</th><th>Phone</th><th>Doctor</th><th>Date</th><th>Time</th><th>Status</th></tr></thead>'
                f'<tbody>{"".join(rows_html)}</tbody></table></div>',
                unsafe_allow_html=True,
            )

            csv_bytes = df_appts.to_csv(index=False).encode("utf-8")
            st.download_button(
                "Download CSV",
                data=csv_bytes,
                file_name=f"noor_skin_appointments_{today_str}.csv",
                mime="text/csv",
                key="btn_download_appts_csv",
            )

            # Cancel upcoming booked appointments (today onward)
            upcoming_booked = [
                (orig_idx, r) for orig_idx, r in filtered_appts
                if (r.get("status") or "booked").strip().lower() == "booked"
                and (not (r.get("date") or "").strip() or (r.get("date") or "").strip() >= today_str)
            ]
            if upcoming_booked:
                st.markdown("#### Cancel an upcoming appointment")
                for orig_idx, r in upcoming_booked:
                    ref_id_row = (r.get("ref_id") or "").strip()
                    pat = (r.get("patient_name") or "").strip()
                    phone_row = (r.get("phone") or "").strip()
                    doc = (r.get("doctor") or "").strip()
                    dt = (r.get("date") or "").strip()
                    t = (r.get("time") or "").strip()
                    ref_part = f"{html.escape(ref_id_row)} &mdash; " if ref_id_row else ""
                    phone_part = f" ({html.escape(phone_row)})" if phone_row else ""

                    if st.session_state.admin_confirm_cancel_idx == orig_idx:
                        st.warning(f"Are you sure you want to cancel **{pat}**" + (f" (`{ref_id_row}`)" if ref_id_row else "") + f" with **{doc}** on **{dt}** at **{t}**?")
                        cc1, cc2, _ = st.columns([1, 1, 2])
                        with cc1:
                            if st.button("Yes, cancel", key=f"adm_confirm_cancel_{orig_idx}", type="primary", use_container_width=True):
                                appt_rows_full[orig_idx]["status"] = "cancelled"
                                ok, err = write_csv_rows(APPOINTMENTS_FILE, appt_fieldnames, appt_rows_full)
                                if not ok:
                                    st.error(err)
                                else:
                                    if agent.slots_have_status(SLOTS_FILE):
                                        agent.free_slot_in_timetable(doc, t)
                                    detail_txt = f"Patient: {pat} | Doctor: {doc}" + (f" | Date: {dt}" if dt else "") + f" | Time: {t}"
                                    append_admin_review_log("admin_cancellation", detail_txt, reviewed="yes")
                                    st.session_state.admin_confirm_cancel_idx = None
                                    st.rerun()
                        with cc2:
                            if st.button("Keep", key=f"adm_keep_appt_{orig_idx}", use_container_width=True):
                                st.session_state.admin_confirm_cancel_idx = None
                                st.rerun()
                    else:
                        ac1, ac2 = st.columns([4.2, 1])
                        with ac1:
                            st.markdown(
                                f'<div class="admin-card">'
                                f'{ref_part}<strong>{html.escape(pat)}</strong>{phone_part} &mdash; {html.escape(doc)} &bull; {html.escape(dt)} at {html.escape(t)}'
                                f'</div>',
                                unsafe_allow_html=True,
                            )
                        with ac2:
                            if st.button("Cancel", key=f"adm_req_cancel_{orig_idx}", use_container_width=True):
                                st.session_state.admin_confirm_cancel_idx = orig_idx
                                st.rerun()

# --- TAB 4: SCHEDULE CONTROL ---
with tab_sched:
    if st.session_state.schedule_warning_msg:
        st.warning(st.session_state.schedule_warning_msg)
        st.session_state.schedule_warning_msg = ""
    if st.session_state.schedule_success_msg:
        st.success(st.session_state.schedule_success_msg)
        st.session_state.schedule_success_msg = ""

    st.markdown("#### Block a slot or full day")
    sc1, sc2 = st.columns(2)
    with sc1:
        blk_doc = st.selectbox("Doctor", agent.DOCTOR_NAMES, key="sched_blk_doc")
        blk_scope = st.radio("Scope", ["Single slot", "Whole day (ALL)"], horizontal=True, key="sched_blk_scope")
    with sc2:
        max_bookable_date = today_date + timedelta(days=agent.MAX_DAYS_AHEAD)
        blk_date = st.date_input(
            "Date",
            value=today_date,
            min_value=today_date,
            max_value=max_bookable_date,
            key="sched_blk_date",
        )
        if blk_scope == "Single slot":
            blk_time = st.selectbox("Time slot", agent.VALID_SLOTS, key="sched_blk_time")
        else:
            blk_time = "ALL"

    blk_reason = st.text_input("Reason (optional)", placeholder="e.g. Conference, Doctor leave", key="sched_blk_reason").strip()
    blk_date_str = blk_date.strftime("%Y-%m-%d")

    # Check if selected block overlaps existing booked appointments
    _, appt_rows_sched = read_csv_rows(APPOINTMENTS_FILE)
    overlaps = []
    for r in appt_rows_sched:
        if (r.get("status") or "booked").strip().lower() != "booked":
            continue
        r_doc = agent.normalize_doctor(r.get("doctor")) or (r.get("doctor") or "").strip()
        r_dt = (r.get("date") or "").strip()
        r_t = (r.get("time") or "").strip()
        if r_doc.lower() == blk_doc.lower() and r_dt == blk_date_str:
            if blk_time == "ALL" or r_t.lower() == blk_time.lower():
                overlaps.append(f"{(r.get('patient_name') or '').strip()} ({r_t})")

    if overlaps:
        st.warning(
            f"Warning: {len(overlaps)} existing booked appointment(s) overlap this selection: "
            f"{', '.join(overlaps)}. Blocking will NOT cancel them automatically."
        )

    if st.button("Block", type="primary", key="btn_sched_block"):
        blk_fields, current_blocks = read_csv_rows(BLOCKED_SLOTS_FILE)
        if not blk_fields:
            blk_fields = ["doctor", "date", "time", "reason"]

        already_exists = any(
            (r.get("doctor") or "").strip().lower() == blk_doc.lower()
            and (r.get("date") or "").strip() == blk_date_str
            and (r.get("time") or "").strip().upper() == blk_time.upper()
            for r in current_blocks
        )
        if already_exists:
            st.info(f"{blk_doc} on {blk_date_str} ({blk_time}) is already blocked.")
        else:
            current_blocks.append({
                "doctor": blk_doc,
                "date": blk_date_str,
                "time": blk_time,
                "reason": blk_reason,
            })
            ok, err = write_csv_rows(BLOCKED_SLOTS_FILE, blk_fields, current_blocks)
            if not ok:
                st.error(err)
            else:
                if overlaps:
                    st.session_state.schedule_warning_msg = (
                        f"Blocked {blk_doc} on {blk_date_str} ({blk_time}). Note: {len(overlaps)} existing booked "
                        f"appointment(s) still remain booked ({', '.join(overlaps)})."
                    )
                else:
                    st.session_state.schedule_success_msg = f"Blocked {blk_doc} on {blk_date_str} ({blk_time})."
                st.rerun()

    st.markdown('<div class="clinic-header-divider"></div>', unsafe_allow_html=True)
    st.markdown("#### Current blocks")

    blk_fields, current_blocks = read_csv_rows(BLOCKED_SLOTS_FILE)
    if not current_blocks:
        render_empty_state("🗓️", "No blocked slots right now.", "Use the form above to block a single slot or a doctor's full day.")
    else:
        for idx, b in enumerate(current_blocks):
            b_doc = (b.get("doctor") or "").strip()
            b_dt = (b.get("date") or "").strip()
            b_t = (b.get("time") or "").strip()
            b_reason = (b.get("reason") or "").strip()
            reason_html = f" &mdash; <em>{html.escape(b_reason)}</em>" if b_reason else ""

            bc1, bc2 = st.columns([4.2, 1])
            with bc1:
                st.markdown(
                    f'<div class="admin-card">'
                    f'<strong>{html.escape(b_doc)}</strong> &bull; {html.escape(b_dt)} &bull; {html.escape(b_t)}{reason_html}'
                    f'</div>',
                    unsafe_allow_html=True,
                )
            with bc2:
                if st.button("Unblock", key=f"btn_unblock_{idx}", use_container_width=True):
                    remaining = [row for i, row in enumerate(current_blocks) if i != idx]
                    ok, err = write_csv_rows(BLOCKED_SLOTS_FILE, blk_fields or ["doctor", "date", "time", "reason"], remaining)
                    if not ok:
                        st.error(err)
                    else:
                        st.rerun()
