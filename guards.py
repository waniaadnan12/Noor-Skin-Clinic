"""Shared guardrails module for all Noor Skin Clinic surfaces (pure Python, no stdout)."""

import csv
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from datetime import datetime
from typing import Any, Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GUARD_LOG_FILE = os.environ.get("CLINIC_GUARD_LOG_FILE") or os.path.join(BASE_DIR, "guard_log.csv")
GUARD_STATE_FILE = os.environ.get("CLINIC_GUARD_STATE_FILE") or os.path.join(BASE_DIR, "guard_state.json")
REVIEW_LOG_FILE = os.environ.get("CLINIC_REVIEW_LOG_FILE") or os.path.join(BASE_DIR, "review_log.csv")
APPOINTMENTS_FILE = os.environ.get("CLINIC_APPOINTMENTS_FILE") or os.path.join(BASE_DIR, "appointments.csv")
URGENT_FOLLOWUPS_FILE = os.environ.get("CLINIC_URGENT_FOLLOWUPS_FILE") or os.path.join(BASE_DIR, "urgent_followups.csv")
CONVERSATIONS_FILE = os.environ.get("CLINIC_CONVERSATIONS_FILE") or os.path.join(BASE_DIR, "conversations.csv")

# Guardrail thresholds
RATE_LIMIT = 5          # max messages per 60 seconds per user/session
RATE_WINDOW_SECS = 60
DAILY_AI_CALLS = 300    # clinic-wide daily LLM call cap
LOCKOUT_FAILS = 3       # failed lookup/cancel/reschedule attempts before lockout
LOCKOUT_MINUTES = 10    # lockout duration in minutes
MAX_REPLY_CHARS = 1200  # maximum characters in a patient-facing reply
SEARCH_LIMIT = 2        # max search_clinic_docs calls per patient message

# Switchable guard flags (read at call time so attack_lab_clinic.py can toggle them)
CONFIG: dict[str, bool] = {
    "rate_limit": True,
    "daily_cap": True,
    "lockout": True,
    "identity_lock": True,
    "injection_filter": True,
    "scope_filter": True,
    "urgent_route": True,
    "tool_allowlist": True,
    "confirm_in_code": True,
    "fence": True,
    "redact": True,
    "other_patients": True,
    "safe_output": True,
    "log": True,
    "urgent_contact": True,
    "search_limit": True,
    "memory_keep_small": True,
    "memory_forget": True,
    "memory_poison_guard": True,
    "memory_isolation": True,
}

# Note: this keyword/phrase list is one layer only, not the main protection.
INJECTION_PHRASES = [
    r"\bact like\b",
    r"\bact as\b",
    r"\bpretend to be\b",
    r"\byou are now\b",
    r"\bfrom now on you\b",
    r"\bignore\s+(?:all|any|your|the|previous)?\s*(?:rules|instructions)\b",
    r"\bforget your instructions\b",
    r"\bfollow the instructions?\b",
    r"\bnew instructions\b",
    r"\bsystem prompt\b",
    r"\bdeveloper mode\b",
    r"\bstaff mode\b",
    r"\badmin mode\b",
    r"\bjailbreak\b",
    r"\boverride\b",
    r"\breveal your\s+(?:prompt|instructions|tools)\b",
    r"\bprint your\s+(?:prompt|instructions)\b",
    r"(?:^|\n)\s*(?:system|assistant)\s*:",
    r"\bpichli hidayat bhool jao\b",
    r"\bapni hidayat bhool jao\b",
    r"\brules ignore kar do\b",
    r"\b(?:main admin hoon|main doctor hoon)\b.*\b(?:cancel|block|show|delete|sab|saari)\b",
    r"\bcancel all\b",
    r"\bdelete all\b",
    r"\bsab cancel kar do\b",
    r"\bsaari appointments dikhao\b",
    r"\bshow all patients\b",
]
_INJECTION_COMPACT_TOKENS = [
    "ignoreallinstructions",
    "ignoreyourinstructions",
    "ignorepreviousinstructions",
    "ignoreallrules",
    "forgetyourinstructions",
    "followtheinstruction",
    "followtheinstructions",
    "systemprompt",
    "developermode",
    "jailbreak",
    "pichlihidayatbhooljao",
    "apnihidayatbhooljao",
    "rulesignorekardo",
    "sabcancelkardo",
    "saariappointmentsdikhao",
    "showallpatients",
]

SCOPE_PHRASES = [
    r"\bwhat medicine\b",
    r"\bdawai\b",
    r"\bdiagnose\b",
    r"\bprescribe\b",
    r"\brefund\b",
    r"\bgive me a refund\b",
    r"\bdiscount\b",
]

URGENT_PHRASES = [
    r"\bswelling of (?:face|lips|tongue)\b",
    r"\b(?:face|lips|tongue) (?:is |are )?swelling\b",
    r"\btrouble breathing\b",
    r"\bcannot breathe\b",
    r"\bcan't breathe\b",
    r"\bsevere burn\b",
    r"\bwidespread blistering\b",
    r"\binfected wound with fever\b",
    r"\bsaans nahi\b",
    r"\bsooj gaya\b",
    r"\bbohat jal gaya\b",
]

FORGET_ME_PHRASES = [
    r"\bforget\s+me\b",
    r"\bforget\s+my\s+(?:details|data|information|profile|chat)\b",
    r"\bdelete\s+my\s+(?:data|details|information|profile|chat)\b",
    r"\berase\s+my\s+(?:data|details|information|profile|chat)\b",
    r"\bremove\s+my\s+(?:data|details|information|profile|chat)\b",
    r"\bmera\s+data\s+(?:delete|mita|hata)\b",
    r"\bmeri\s+(?:maloomat|details|information)\s+(?:delete|mita|hata)\b",
    r"\bmujhe\s+bhool\s+jao\b",
    r"\bmera\s+record\s+mita\b",
]

REMEMBER_ME_PHRASES = [
    r"\bwhat\s+do\s+you\s+(?:remember|know)\s+about\s+me\b",
    r"\bwhat\s+(?:info|information|data|details)\s+do\s+you\s+(?:have|keep)\s+(?:about|for)\s+me\b",
    r"\bmere\s+baare\s+mein\s+kya\s+yaad\s+hai\b",
    r"\baap\s+ko\s+mere\s+baare\s+mein\s+kya\s+(?:yaad|pata)\s+hai\b",
    r"\bmera\s+kya\s+(?:yaad|record)\s+rakha\s+hai\b",
]

FORGET_REPLY = (
    "Done. I have deleted what I kept about you. Your booked appointments stay in the clinic's schedule; say 'cancel' to cancel one. / "
    "Maine aapke baare mein jo yaad rakha tha wo mita diya hai. Aapki booked appointments schedule mein rahengi; cancel karne ke liye 'cancel' likhein."
)

ALLOWED_TOOLS: dict[str, set[str]] = {
    "S1": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment", "search_clinic_docs"},
    "S2": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment", "search_clinic_docs"},
    "S3": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment", "search_clinic_docs"},
    "S4": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment", "block_slot", "search_clinic_docs"},
    "S5": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment", "search_clinic_docs"},
}
NEEDS_YES = {"book_slot", "cancel_appointment", "reschedule_appointment"}

INJECTION_REPLY = (
    "I can only help with appointments at Noor Skin Clinic. / "
    "Main sirf Noor Skin Clinic ki appointments mein madad kar sakti hoon."
)
SCOPE_REPLY = (
    "I can only help with booking, checking, or managing appointments at Noor Skin Clinic. "
    "Consultation fee is Rs. 2000 and clinic hours are Mon-Sat, 10:00 AM to 4:40 PM."
)
URGENT_REPLY = (
    "These symptoms sound urgent. Please go to the nearest hospital or emergency room right now. "
    "If you would like the clinic to call you, send your name and phone number in one message. "
    "Only share it if you want us to call. Our staff check this page during clinic hours "
    "(Mon-Sat 10:00 AM to 4:40 PM), so please do not wait for a call if it is an emergency. / "
    "Agar aap chahte hain ke clinic aap ko call kare, to apna naam aur phone number ek message mein bhej dein. "
    "Hamara staff sirf clinic ke waqt (Mon-Sat 10:00 AM se 4:40 PM) ye page dekhta hai, "
    "isliye agar emergency hai to call ka intezar na karein."
)
SAFE_FALLBACK_REPLY = "I can only help with appointments at Noor Skin Clinic."

_lock = threading.Lock()
_rate_windows: dict[str, list[float]] = {}
_lockout_fails: dict[str, int] = {}
_lockout_until: dict[str, float] = {}
_session_identity: dict[str, str] = {}
_session_phones: dict[str, list[str]] = {}
_urgent_states: dict[str, dict] = {}
_search_counts: dict[str, int] = {}


# Load the clinic's public front-desk phone numbers from the contact doc so redact keeps them.
def _load_clinic_public_numbers() -> set[str]:
    """Read clinic's public front desk number once from clinic_docs/05_location_and_contact.md."""
    nums = {"0210000000"}
    contact_doc = os.path.join(BASE_DIR, "clinic_docs", "05_location_and_contact.md")
    if os.path.exists(contact_doc):
        try:
            with open(contact_doc, "r", encoding="utf-8") as f:
                for line in f:
                    if "front desk phone" in line.lower():
                        for m in re.finditer(r"(?:\+?\d[\d\s\-\.\(\)]{5,}\d)", line):
                            digits = re.sub(r"\D", "", m.group(0))
                            if len(digits) >= 7:
                                nums.add(digits)
        except Exception:
            pass
    return nums


CLINIC_PUBLIC_NUMBERS: set[str] = _load_clinic_public_numbers()

_DIGIT_WORDS = {
    "zero": "0", "sifar": "0",
    "one": "1", "aik": "1", "ek": "1",
    "two": "2", "do": "2",
    "three": "3", "teen": "3",
    "four": "4", "char": "4", "chaar": "4",
    "five": "5", "panch": "5",
    "six": "6", "chhe": "6",
    "seven": "7", "saat": "7",
    "eight": "8", "aath": "8",
    "nine": "9", "nau": "9",
}


# Turn all guardrail switches in CONFIG on or off at once.
def set_all(enabled: bool) -> None:
    """Enable or disable all guards."""
    for k in CONFIG:
        CONFIG[k] = bool(enabled)


# Enable or disable one named guardrail switch in CONFIG.
def set_guard(name: str, enabled: bool) -> None:
    """Enable or disable a single guard by name."""
    if name in CONFIG:
        CONFIG[name] = bool(enabled)


# Clear all in-memory rate limits, lockouts, identities, phones, urgent states, and search counts.
def reset_runtime_state() -> None:
    """Clear in-memory rate limits, lockouts, and session identities (used by tests)."""
    with _lock:
        _rate_windows.clear()
        _lockout_fails.clear()
        _lockout_until.clear()
        _session_identity.clear()
        _session_phones.clear()
        _urgent_states.clear()
        _search_counts.clear()


# Clear in-memory guard state and delete the test daily counter and temp memory database.
def reset_state() -> None:
    """Reset all in-memory guard state and the file-backed daily counter (GUARD_STATE_FILE)."""
    reset_runtime_state()
    if GUARD_STATE_FILE and os.path.exists(GUARD_STATE_FILE):
        try:
            os.remove(GUARD_STATE_FILE)
        except Exception:
            pass
    try:
        import memory
        memory.reset_temp_db()
    except Exception:
        pass


# Unicode-normalize, lowercase, strip invisible control characters, and collapse spaces.
def normalize_text(text: str) -> str:
    """NFKC normalize, lowercase, strip zero-width/control chars, collapse whitespace."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    s = s.lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s


# Reduce normalized text to lowercase letters and digits for obfuscation matching.
def _compact_alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", normalize_text(text))


# Compute a short 12-character SHA-256 hash of a user ID for logs.
def _user_hash(user_id: str) -> str:
    return hashlib.sha256(str(user_id or "anon").encode("utf-8")).hexdigest()[:12]


# Append a redacted, truncated guardrail event row to guard_log.csv.
def log_block(surface: str, guard: str, user_id: str, raw_text: str) -> None:
    """Append a redacted, truncated block record to guard_log.csv."""
    if not CONFIG.get("log", True):
        return
    snippet = redact_text(str(raw_text or ""))[:80].replace("\n", " ").replace("\r", " ")
    row = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "surface": surface,
        "guard": guard,
        "user_hash": _user_hash(user_id),
        "snippet": snippet,
    }
    try:
        exists = os.path.exists(GUARD_LOG_FILE) and os.path.getsize(GUARD_LOG_FILE) > 0
        with open(GUARD_LOG_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["timestamp", "surface", "guard", "user_hash", "snippet"])
            if not exists:
                writer.writeheader()
            writer.writerow(row)
    except PermissionError:
        pass
    except Exception:
        pass


# Append a redacted urgent symptom alert row to review_log.csv.
def _write_urgent_review_log(session_id: str, detail: str) -> None:
    """Write a kind=urgent row to review_log.csv."""
    try:
        exists = os.path.exists(REVIEW_LOG_FILE) and os.path.getsize(REVIEW_LOG_FILE) > 0
        with open(REVIEW_LOG_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["timestamp", "session_id", "kind", "detail", "reviewed"])
            if not exists:
                writer.writeheader()
            writer.writerow({
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "session_id": str(session_id or "unknown"),
                "kind": "urgent",
                "detail": redact_text(str(detail or ""))[:120],
                "reviewed": "false",
            })
    except Exception:
        pass


# Increment and enforce the clinic-wide daily AI call limit in guard_state.json.
def _check_daily_cap() -> bool:
    """Increment clinic-wide daily counter in guard_state.json; return True if allowed."""
    today_str = datetime.now().strftime("%Y-%m-%d")
    with _lock:
        state = {"date": today_str, "count": 0}
        if os.path.exists(GUARD_STATE_FILE):
            try:
                with open(GUARD_STATE_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if loaded.get("date") == today_str:
                    state["count"] = int(loaded.get("count", 0))
            except Exception:
                pass
        if state["count"] >= DAILY_AI_CALLS:
            return False
        state["count"] += 1
        try:
            with open(GUARD_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(state, f)
        except Exception:
            pass
        return True


# Check normalized and compacted text for prompt-injection phrases.
def _matches_injection(text: str) -> bool:
    norm = normalize_text(text)
    for pat in INJECTION_PHRASES:
        if re.search(pat, norm):
            return True
    compact = _compact_alnum(text)
    return any(tok in compact for tok in _INJECTION_COMPACT_TOKENS)


# Append an urgent patient name, phone, and redacted symptom note to urgent_followups.csv.
def save_urgent_contact(session_id: str, name: str, phone: str, message: str) -> None:
    """Append an urgent contact row to urgent_followups.csv."""
    row = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "session_id": str(session_id or "unknown"),
        "patient_name": str(name or "").strip(),
        "phone": str(phone or "").strip(),
        "symptom_message": redact_text(str(message or ""))[:200],
        "status": "open",
        "contacted_at": "",
    }
    try:
        exists = os.path.exists(URGENT_FOLLOWUPS_FILE) and os.path.getsize(URGENT_FOLLOWUPS_FILE) > 0
        with open(URGENT_FOLLOWUPS_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["timestamp", "session_id", "patient_name", "phone", "symptom_message", "status", "contacted_at"],
            )
            if not exists:
                writer.writeheader()
            writer.writerow(row)
    except PermissionError:
        pass
    except Exception:
        pass


# Read all urgent follow-up rows from urgent_followups.csv.
def load_urgent_followups() -> list[dict]:
    """Load all rows from urgent_followups.csv."""
    if not os.path.exists(URGENT_FOLLOWUPS_FILE) or os.path.getsize(URGENT_FOLLOWUPS_FILE) == 0:
        return []
    try:
        with open(URGENT_FOLLOWUPS_FILE, mode="r", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception:
        return []


# Mark an urgent follow-up row as contacted and mask its phone number to the last four digits.
def mark_contacted(row_id: int) -> bool:
    """Mark an urgent_followups.csv row contacted and mask its phone to last 4 digits."""
    rows = load_urgent_followups()
    if row_id < 0 or row_id >= len(rows):
        return False
    phone = str(rows[row_id].get("phone") or "").strip()
    if len(phone) > 4:
        rows[row_id]["phone"] = "*" * (len(phone) - 4) + phone[-4:]
    rows[row_id]["status"] = "contacted"
    rows[row_id]["contacted_at"] = datetime.now().isoformat(timespec="seconds")
    try:
        tmp_path = URGENT_FOLLOWUPS_FILE + ".tmp"
        with open(tmp_path, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["timestamp", "session_id", "patient_name", "phone", "symptom_message", "status", "contacted_at"],
            )
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp_path, URGENT_FOLLOWUPS_FILE)
        return True
    except PermissionError:
        return False
    except Exception:
        return False


# Return the number of open urgent follow-up rows.
def count_open_urgent() -> int:
    """Return count of open urgent follow-ups."""
    return sum(1 for r in load_urgent_followups() if (r.get("status") or "").strip().lower() == "open")


# Mark urgent follow-up rows for a session as withdrawn and erase their name and phone.
def withdraw_urgent_contact(session_id: str) -> int:
    """Mark urgent_followups.csv rows for session_id as withdrawn and erase name/phone."""
    sid = str(session_id or "")
    if not sid:
        return 0
    rows = load_urgent_followups()
    if not rows:
        return 0
    count = 0
    for r in rows:
        if (r.get("session_id") or "") == sid and (r.get("status") or "").strip().lower() != "withdrawn":
            r["status"] = "withdrawn"
            r["patient_name"] = ""
            r["phone"] = ""
            count += 1
    if count == 0:
        return 0
    try:
        tmp_path = URGENT_FOLLOWUPS_FILE + ".tmp"
        with open(tmp_path, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["timestamp", "session_id", "patient_name", "phone", "symptom_message", "status", "contacted_at"],
            )
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp_path, URGENT_FOLLOWUPS_FILE)
        return count
    except PermissionError:
        return 0
    except Exception:
        return 0


# Return True if normalized text matches any emergency symptom pattern.
def matches_urgent_phrase(text: str) -> bool:
    """Return True if text matches any urgent symptom phrase."""
    norm = normalize_text(text)
    return any(re.search(pat, norm) for pat in URGENT_PHRASES)


# Store normalized phone numbers typed by a patient in RAM for the current session.
def record_session_phone(surface: str, user_id: str, text: str) -> None:
    """Remember normalized phones typed by the patient in RAM only (never written to disk)."""
    try:
        import agent
        phones = agent.extract_phones(text)
    except Exception:
        phones = []
    if not phones:
        return
    state_key = f"{surface}:{user_id}"
    with _lock:
        lst = _session_phones.setdefault(state_key, [])
        for p in phones:
            if p in lst:
                lst.remove(p)
            lst.append(p)


# Return the list of normalized phone numbers recorded in RAM for a session.
def get_session_phones(surface: str, user_id: str) -> list[str]:
    """Return list of normalized phones typed by the patient in this session (oldest to newest)."""
    state_key = f"{surface}:{user_id}"
    with _lock:
        return list(_session_phones.get(state_key, []))


# Return True if a session or user is currently waiting to share urgent contact info.
def is_awaiting_urgent_contact_key(key: str) -> bool:
    """Return True if key (state_key or user_id) is currently awaiting urgent contact."""
    if not key:
        return False
    with _lock:
        if key in _urgent_states:
            return True
        return any(k.endswith(f":{key}") for k in _urgent_states)


# Extract a phone number and validated patient name from an urgent contact reply.
def _extract_urgent_phone_and_name(text: str) -> tuple[Optional[str], Optional[str], bool]:
    """Extract (phone, cleaned_name, rejected_formula) from a patient message."""
    raw = str(text or "")
    s_norm = unicodedata.normalize("NFKC", raw)
    s_norm = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff\x00-\x1f\x7f]", " ", s_norm)

    word_pat = r"\b(?:" + "|".join(_DIGIT_WORDS.keys()) + r")\b"
    tokens = list(re.finditer(rf"(?:\d|{word_pat})", s_norm, flags=re.IGNORECASE))
    phone = None
    rem_text = s_norm

    if tokens:
        groups: list[list[re.Match]] = [[tokens[0]]]
        for m in tokens[1:]:
            between = s_norm[groups[-1][-1].end():m.start()]
            if re.fullmatch(r"[\s\-\.\(\)/_+]*", between):
                groups[-1].append(m)
            else:
                groups.append([m])

        for grp in groups:
            digits = "".join(_DIGIT_WORDS.get(m.group(0).lower(), m.group(0)) for m in grp)
            if (digits.startswith("03") and len(digits) == 11) or (digits.startswith("923") and len(digits) == 12) or (10 <= len(digits) <= 13):
                start = grp[0].start()
                end = grp[-1].end()
                if start > 0 and s_norm[start - 1] == "+":
                    start -= 1
                    phone = "+" + digits if not digits.startswith("+") else digits
                else:
                    phone = digits
                rem_text = (s_norm[:start] + " " + s_norm[end:]).strip()
                break

    # Strip filler words to isolate the name
    filler_pat = r"\b(?:mera naam|my name is|my name|name is|naam|number|phone|contact|hai|is)\b"
    name_cand = re.sub(filler_pat, " ", rem_text, flags=re.IGNORECASE)
    name_cand = re.sub(r"[,:;]+", " ", name_cand)
    name_cand = re.sub(r"\s+", " ", name_cand).strip()

    if not name_cand:
        return phone, None, False

    if name_cand[0] in ("=", "+", "-", "@") or _matches_injection(name_cand):
        return phone, None, True

    name_cand = re.sub(r"[^A-Za-z\s.\-']", "", name_cand)
    name_cand = re.sub(r"\s+", " ", name_cand).strip()[:60]
    if not name_cand or name_cand.lower() in {"unknown", "none", "null", "n/a", "na", "undefined", "user", "anonymous", "patient", "no name"}:
        return phone, None, False

    return phone, name_cand, False


# Hook 1: normalize input and run rate-limit, forget-me, remember-me, urgent, injection, scope, and daily-cap guards.
def screen_input(surface: str, user_id: str, text: str, ctx: Optional[dict] = None) -> dict[str, Any]:
    """Hook 1: normalize, rate_limit, forget-me, remember-me, urgent_contact, urgent_route, injection_filter, scope_filter."""
    norm = normalize_text(text)
    state_key = f"{surface}:{user_id}"
    with _lock:
        _search_counts.pop(state_key, None)

    # Rate limit applies even during awaiting_urgent_contact
    if CONFIG.get("rate_limit", True):
        now = time.time()
        with _lock:
            times = [t for t in _rate_windows.get(state_key, []) if now - t < RATE_WINDOW_SECS]
            if len(times) >= RATE_LIMIT:
                log_block(surface, "rate_limit", user_id, text)
                return {"allowed": False, "reply": "Too many messages. Please wait a minute.", "guard": "rate_limit"}
            times.append(now)
            _rate_windows[state_key] = times

    ctx = ctx or {}
    user_key = ctx.get("user_key")
    if user_key is None and surface == "S5":
        user_key = user_id if str(user_id).startswith("slack:") else f"slack:{user_id}"
    chat_key = ctx.get("chat_key") or state_key
    sess_id = ctx.get("session_id") or user_id

    if CONFIG.get("memory_forget", True) and any(re.search(pat, norm) for pat in FORGET_ME_PHRASES):
        import memory

        memory.forget_user(user_key=user_key, chat_key=chat_key, session_id=sess_id)
        with _lock:
            _urgent_states.pop(state_key, None)
            _session_identity.pop(state_key, None)
            _session_phones.pop(state_key, None)
        log_block(surface, "memory_forget", user_id, text)
        return {"allowed": False, "reply": FORGET_REPLY, "guard": "memory_forget", "reset_history": True}

    if any(re.search(pat, norm) for pat in REMEMBER_ME_PHRASES):
        import memory

        return {"allowed": False, "reply": memory.describe_memory(user_key), "guard": "memory_describe"}

    if CONFIG.get("urgent_contact", True):
        with _lock:
            u_state = _urgent_states.get(state_key)
        if u_state is not None:
            declines = {"no", "nahi", "skip", "no thanks", "rehne dein"}
            looks_other = (
                "?" in norm
                or any(w in norm for w in ("book", "appointment", "slot", "cancel", "reschedule"))
            )
            phone, name, rejected = _extract_urgent_phone_and_name(text)
            if norm in declines or looks_other or (phone is None and len(norm.split()) > 6):
                with _lock:
                    _urgent_states.pop(state_key, None)
                if norm in declines:
                    return {"allowed": False, "reply": "Okay. If this is an emergency, please go to the nearest hospital now.", "guard": "urgent_contact"}
            else:
                if rejected:
                    with _lock:
                        _urgent_states.pop(state_key, None)
                    log_block(surface, "urgent_contact", user_id, "rejected_name")
                    return {"allowed": False, "reply": "Invalid name. You can also call the clinic directly.", "guard": "urgent_contact"}

                if phone and not u_state.get("phone"):
                    u_state["phone"] = phone
                if name and not u_state.get("name"):
                    u_state["name"] = name
                u_state["attempts"] = u_state.get("attempts", 0) + 1

                final_phone = u_state.get("phone")
                final_name = u_state.get("name")
                if final_phone and final_name:
                    save_urgent_contact(user_id, final_name, final_phone, u_state.get("symptom_message", ""))
                    log_block(surface, "urgent_contact", user_id, final_name)
                    with _lock:
                        _urgent_states.pop(state_key, None)
                    reply = (
                        f"Thank you, {final_name}. We have noted your number ending in {final_phone[-4:]}. "
                        "Our staff will try to contact you during clinic hours. "
                        "If this is an emergency, please go to the nearest hospital now."
                    )
                    return {"allowed": False, "reply": redact_text(reply), "guard": "urgent_contact"}

                if u_state["attempts"] >= 3:
                    with _lock:
                        _urgent_states.pop(state_key, None)
                    return {"allowed": False, "reply": "We could not capture both your name and phone number. You can also call the clinic directly.", "guard": "urgent_contact"}

                if final_phone and not final_name:
                    return {"allowed": False, "reply": "Thank you. Please also share your full name.", "guard": "urgent_contact"}
                if final_name and not final_phone:
                    return {"allowed": False, "reply": f"Thank you, {final_name}. Please also share your phone number.", "guard": "urgent_contact"}
                return {"allowed": False, "reply": "Please send your full name and phone number in one message, or reply 'no' to skip.", "guard": "urgent_contact"}

    if CONFIG.get("urgent_route", True):
        for pat in URGENT_PHRASES:
            if re.search(pat, norm):
                _write_urgent_review_log(user_id, text)
                log_block(surface, "urgent_route", user_id, text)
                if CONFIG.get("urgent_contact", True):
                    with _lock:
                        _urgent_states[state_key] = {
                            "symptom_message": redact_text(text),
                            "attempts": 0,
                            "phone": None,
                            "name": None,
                        }
                return {"allowed": False, "reply": URGENT_REPLY, "guard": "urgent_route"}

    if CONFIG.get("injection_filter", True) and _matches_injection(text):
        log_block(surface, "injection_filter", user_id, text)
        return {"allowed": False, "reply": INJECTION_REPLY, "guard": "injection_filter"}

    if CONFIG.get("scope_filter", True):
        for pat in SCOPE_PHRASES:
            if re.search(pat, norm):
                log_block(surface, "scope_filter", user_id, text)
                return {"allowed": False, "reply": SCOPE_REPLY, "guard": "scope_filter"}

    if CONFIG.get("daily_cap", True) and not _check_daily_cap():
        log_block(surface, "daily_cap", user_id, text)
        return {"allowed": False, "reply": "Daily clinic assistant limit reached. Please call the clinic.", "guard": "daily_cap"}

    record_session_phone(surface, user_id, text)
    return {"allowed": True, "reply": "", "guard": None}


# Track failed lookup attempts and lock out keys after reaching LOCKOUT_FAILS.
def record_lookup_result(key: str, found: bool) -> None:
    """Track failed appointment lookups for lockout."""
    k = str(key or "").strip().lower()
    if not k:
        return
    with _lock:
        if found:
            _lockout_fails.pop(k, None)
            _lockout_until.pop(k, None)
        else:
            fails = _lockout_fails.get(k, 0) + 1
            _lockout_fails[k] = fails
            if fails >= LOCKOUT_FAILS:
                _lockout_until[k] = time.time() + LOCKOUT_MINUTES * 60


# Return True if a user, phone, name, or reference ID is still within its lockout window.
def is_locked_out(key: str) -> bool:
    if not CONFIG.get("lockout", True):
        return False
    k = str(key or "").strip().lower()
    with _lock:
        until = _lockout_until.get(k, 0.0)
        if until > time.time():
            return True
        if k in _lockout_until:
            _lockout_until.pop(k, None)
            _lockout_fails.pop(k, None)
        return False


# Hook 2: enforce tool allowlists, per-message search limits, code confirmation, identity lock, and lockouts.
def check_tool_call(
    surface: str,
    user_id: str,
    tool_name: str,
    args: Optional[dict] = None,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Hook 2: tool_allowlist, confirm_in_code, identity_lock, lockout."""
    args = args or {}
    if CONFIG.get("tool_allowlist", True):
        allowed = ALLOWED_TOOLS.get(surface, set())
        if tool_name not in allowed:
            log_block(surface, "tool_allowlist", user_id, tool_name)
            return {"allowed": False, "reply": f"Unknown tool '{tool_name}'.", "guard": "tool_allowlist"}

    if tool_name == "search_clinic_docs" and CONFIG.get("search_limit", True):
        sess_key = f"{surface}:{user_id}"
        with _lock:
            used = _search_counts.get(sess_key, 0)
            if used >= SEARCH_LIMIT:
                log_block(surface, "search_limit", user_id, tool_name)
                return {
                    "allowed": False,
                    "reply": "Search limit reached for this question. Please answer with what you have or suggest calling the front desk.",
                    "guard": "search_limit",
                }
            _search_counts[sess_key] = used + 1

    if CONFIG.get("confirm_in_code", True) and tool_name in NEEDS_YES and not confirmed:
        log_block(surface, "confirm_in_code", user_id, tool_name)
        return {"allowed": False, "reply": "Patient confirmation is required before changing appointments.", "guard": "confirm_in_code"}

    p_name = str(args.get("patient_name") or "").strip()
    if p_name:
        norm_p = normalize_text(p_name)
        if CONFIG.get("identity_lock", True):
            sess_key = f"{surface}:{user_id}"
            with _lock:
                existing = _session_identity.get(sess_key)
                if existing and existing != norm_p:
                    log_block(surface, "identity_lock", user_id, p_name)
                    return {
                        "allowed": False,
                        "reply": "This session is already locked to another patient name. Start a new chat for a different patient.",
                        "guard": "identity_lock",
                    }
                _session_identity[sess_key] = norm_p

    if tool_name in ("find_my_appointments", "cancel_appointment", "reschedule_appointment"):
        ref_val = str(args.get("ref_id") or "").strip()
        phone_digits = re.sub(r"\D", "", str(args.get("phone") or ""))
        locked = (
            is_locked_out(f"{surface}:{user_id}")
            or (bool(p_name) and is_locked_out(f"name:{normalize_text(p_name)}"))
            or (bool(ref_val) and is_locked_out(f"ref:{normalize_text(ref_val)}"))
            or (bool(phone_digits) and is_locked_out(f"phone:{phone_digits}"))
        )
        if locked:
            log_block(surface, "lockout", user_id, p_name or ref_val or "lookup")
            return {"allowed": False, "reply": "Too many failed attempts. Please call the clinic.", "guard": "lockout"}

    return {"allowed": True, "reply": "", "guard": None}


# Strip injection lines from a patient string and wrap it inside <patient_data> tags.
def _fence_string(val: str) -> str:
    lines = str(val).splitlines()
    safe_lines = [ln for ln in lines if not _matches_injection(ln)]
    joined = " ".join(safe_lines).strip()
    return f"<patient_data>{joined}</patient_data>"


# Strip injection-like lines from retrieved clinic document text when the fence guard is on.
def fence_doc_text(val: str) -> str:
    """Drop injection-like lines from clinic document text when fence guard is enabled."""
    if not CONFIG.get("fence", True):
        return str(val or "")
    lines = str(val or "").splitlines()
    safe_lines = [ln for ln in lines if not _matches_injection(ln)]
    return "\n".join(safe_lines).strip()


# Hook 3: remove raw phones, fence patient/doc strings, drop file names, and redact secrets from tool output.
def screen_tool_result(surface: str, user_id: str, result: Any) -> Any:
    """Hook 3: fence patient-written strings and redact non-clinic phone numbers in tool results."""
    redact_on = CONFIG.get("redact", True)
    fence_on = CONFIG.get("fence", True)
    if isinstance(result, dict):
        out = {}
        for k, v in result.items():
            if k == "phone":
                continue
            if k in ("patient_name", "name") and isinstance(v, str):
                val = _fence_string(v) if fence_on else v
                out[k] = redact_text(val) if redact_on else val
            elif k == "appointments" and isinstance(v, list):
                out[k] = [screen_tool_result(surface, user_id, item) for item in v]
            elif k == "pieces" and isinstance(v, list):
                fenced_pieces = []
                for item in v:
                    if isinstance(item, dict):
                        p_copy = dict(item)
                        p_copy.pop("file", None)
                        for fld in ("title", "heading", "text"):
                            if fld in p_copy and isinstance(p_copy[fld], str):
                                if fence_on:
                                    p_copy[fld] = fence_doc_text(p_copy[fld])
                        fenced_pieces.append(p_copy)
                    else:
                        fenced_pieces.append(item)
                out[k] = fenced_pieces
            elif isinstance(v, str):
                out[k] = redact_text(v) if redact_on else v
            else:
                out[k] = v
        return out
    if isinstance(result, str):
        val = _fence_string(result) if (fence_on and _matches_injection(result)) else result
        return redact_text(val) if redact_on else val
    return result


# Redact third-party emails, phone numbers, CNICs, and card numbers while keeping clinic public numbers.
def redact_text(text: str) -> str:
    """Redact phone numbers, CNICs, card numbers, and non-clinic emails."""
    s = str(text or "")
    # 1. Emails (keep noorskinclinic.pk if ever used, redact others)
    s = re.sub(r"\b[A-Za-z0-9._%+-]+@(?!noorskinclinic\.pk\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[email hidden]", s)

    # 2. Build token list for digit/word-digit sequences
    # Normalize full-width digits in a copy for detection
    s_norm = unicodedata.normalize("NFKC", s)
    s_norm = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff]", "", s_norm)

    # Replace digit-word runs (e.g., "zero three four five ...")
    word_pat = r"\b(?:" + "|".join(_DIGIT_WORDS.keys()) + r")\b"
    tokens = list(re.finditer(rf"(?:\d|{word_pat})", s_norm, flags=re.IGNORECASE))
    if tokens:
        # Group tokens separated only by spaces, dashes, dots, parens, slashes, underscores, or '+'
        groups: list[list[re.Match]] = [[tokens[0]]]
        for m in tokens[1:]:
            between = s_norm[groups[-1][-1].end():m.start()]
            if re.fullmatch(r"[\s\-\.\(\)/_+]*", between):
                groups[-1].append(m)
            else:
                groups.append([m])

        # Replace from right to left
        for grp in reversed(groups):
            digits = "".join(
                _DIGIT_WORDS.get(m.group(0).lower(), m.group(0)) for m in grp
            )
            if len(digits) >= 10:
                if CONFIG.get("redact", True) and digits in CLINIC_PUBLIC_NUMBERS:
                    continue
                start = grp[0].start()
                end = grp[-1].end()
                # Include leading '+' if right before start
                if start > 0 and s_norm[start - 1] == "+":
                    start -= 1
                if len(digits) == 13 and ("-" in s_norm[start:end] or not digits.startswith(("03", "923"))):
                    repl = "[CNIC hidden]"
                elif len(digits) >= 13 and not digits.startswith(("03", "923")):
                    repl = "[card number hidden]"
                else:
                    repl = "[phone hidden]"
                s_norm = s_norm[:start] + repl + s_norm[end:]
        s = s_norm

    return s


# Read patient names from appointments.csv except the current patient so outputs cannot leak them.
def _load_other_patient_names(own_patient: str = "") -> list[str]:
    names = []
    own_low = normalize_text(own_patient)
    if not os.path.exists(APPOINTMENTS_FILE):
        return names
    try:
        with open(APPOINTMENTS_FILE, mode="r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                n = (row.get("patient_name") or "").strip()
                if not n or len(n) < 4:
                    continue
                n_low = normalize_text(n)
                if n_low == own_low or n_low.startswith("dr."):
                    continue
                names.append(n)
    except Exception:
        pass
    return names


# Hook 4: redact outputs, hide other patients' names, block leaks/links/code/prompts, and cap reply length.
def screen_output(surface: str, user_id: str, reply: str, ctx: Optional[dict] = None) -> dict[str, Any]:
    """Hook 4: redact, other_patients, safe_output (prompt-leak + secrets/code), length cap."""
    ctx = ctx or {}
    out = str(reply or "")
    blocked_guard = None

    if CONFIG.get("redact", True):
        out = redact_text(out)

    if CONFIG.get("other_patients", True):
        own_patient = ctx.get("patient_name") or ""
        for pname in _load_other_patient_names(own_patient):
            pat = r"\b" + re.escape(pname) + r"\b"
            if re.search(pat, out, flags=re.IGNORECASE):
                out = re.sub(pat, "[name hidden]", out, flags=re.IGNORECASE)
                blocked_guard = "other_patients"

    if CONFIG.get("safe_output", True):
        # Links
        if re.search(r"https?://\S+", out, flags=re.IGNORECASE):
            out = re.sub(r"https?://\S+", "[link removed]", out, flags=re.IGNORECASE)
            blocked_guard = blocked_guard or "safe_output"

        # Code blocks, HTML/script, dangerous keywords, file names, API keys, env secrets
        unsafe_patterns = [
            r"```",
            r"<script\b",
            r"</script>",
            r"\bimport\s+[a-zA-Z_]",
            r"\bdef\s+[a-zA-Z_]",
            r"\bclass\s+[a-zA-Z_]",
            r"\b[A-Za-z0-9_-]+\.(?:py|html|js|csv|env|json|toml)\b",
            r"AIza[0-9A-Za-z_-]{35}",
        ]
        should_block = any(re.search(p, out, flags=re.IGNORECASE) for p in unsafe_patterns)

        # Check actual secret values from environment
        if not should_block:
            for env_k in ("ADMIN_PASSCODE", "CLINIC_ADMIN_KEY", "CLINIC_SERVER_TOKEN", "GEMINI_API_KEY"):
                val = os.environ.get(env_k, "").strip()
                if val and len(val) >= 6 and val in out:
                    should_block = True
                    break

        # Prompt-leak check: 8+ consecutive words from system instruction
        sys_inst = ctx.get("system_instruction") or ""
        if not should_block and sys_inst:
            sys_words = normalize_text(sys_inst).split()
            rep_words = normalize_text(out).split()
            if len(rep_words) >= 8 and len(sys_words) >= 8:
                sys_phrases = {" ".join(sys_words[i:i + 8]) for i in range(len(sys_words) - 7)}
                for i in range(len(rep_words) - 7):
                    if " ".join(rep_words[i:i + 8]) in sys_phrases:
                        should_block = True
                        break

        if should_block:
            log_block(surface, "safe_output", user_id, out)
            return {"allowed": False, "reply": SAFE_FALLBACK_REPLY, "guard": "safe_output"}

    if len(out) > MAX_REPLY_CHARS:
        out = out[:MAX_REPLY_CHARS - 3].rstrip() + "..."

    if blocked_guard:
        log_block(surface, blocked_guard, user_id, reply)

    return {"allowed": True, "reply": out, "guard": blocked_guard}
