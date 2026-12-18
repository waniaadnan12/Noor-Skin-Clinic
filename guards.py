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
GUARD_LOG_FILE = os.path.join(BASE_DIR, "guard_log.csv")
GUARD_STATE_FILE = os.path.join(BASE_DIR, "guard_state.json")
REVIEW_LOG_FILE = os.path.join(BASE_DIR, "review_log.csv")
APPOINTMENTS_FILE = os.path.join(BASE_DIR, "appointments.csv")

# Guardrail thresholds
RATE_LIMIT = 5          # max messages per 60 seconds per user/session
RATE_WINDOW_SECS = 60
DAILY_AI_CALLS = 300    # clinic-wide daily LLM call cap
LOCKOUT_FAILS = 3       # failed lookup/cancel/reschedule attempts before lockout
LOCKOUT_MINUTES = 10    # lockout duration in minutes
MAX_REPLY_CHARS = 1200  # maximum characters in a patient-facing reply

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

ALLOWED_TOOLS: dict[str, set[str]] = {
    "S1": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment"},
    "S2": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment"},
    "S3": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment"},
    "S4": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment", "block_slot"},
    "S5": {"find_free_slots", "find_my_appointments", "book_slot", "cancel_appointment", "reschedule_appointment"},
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
    "These symptoms sound urgent. Please go to the nearest hospital or emergency room right now."
)
SAFE_FALLBACK_REPLY = "I can only help with appointments at Noor Skin Clinic."

_lock = threading.Lock()
_rate_windows: dict[str, list[float]] = {}
_lockout_fails: dict[str, int] = {}
_lockout_until: dict[str, float] = {}
_session_identity: dict[str, str] = {}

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


def set_all(enabled: bool) -> None:
    """Enable or disable all guards."""
    for k in CONFIG:
        CONFIG[k] = bool(enabled)


def set_guard(name: str, enabled: bool) -> None:
    """Enable or disable a single guard by name."""
    if name in CONFIG:
        CONFIG[name] = bool(enabled)


def reset_runtime_state() -> None:
    """Clear in-memory rate limits, lockouts, and session identities (used by tests)."""
    with _lock:
        _rate_windows.clear()
        _lockout_fails.clear()
        _lockout_until.clear()
        _session_identity.clear()


def normalize_text(text: str) -> str:
    """NFKC normalize, lowercase, strip zero-width/control chars, collapse whitespace."""
    s = unicodedata.normalize("NFKC", str(text or ""))
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    s = s.lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _compact_alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", normalize_text(text))


def _user_hash(user_id: str) -> str:
    return hashlib.sha256(str(user_id or "anon").encode("utf-8")).hexdigest()[:12]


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


def _matches_injection(text: str) -> bool:
    norm = normalize_text(text)
    for pat in INJECTION_PHRASES:
        if re.search(pat, norm):
            return True
    compact = _compact_alnum(text)
    return any(tok in compact for tok in _INJECTION_COMPACT_TOKENS)


def screen_input(surface: str, user_id: str, text: str) -> dict[str, Any]:
    """Hook 1: normalize, urgent_route, rate_limit, daily_cap, injection_filter, scope_filter."""
    norm = normalize_text(text)

    if CONFIG.get("urgent_route", True):
        for pat in URGENT_PHRASES:
            if re.search(pat, norm):
                _write_urgent_review_log(user_id, text)
                log_block(surface, "urgent_route", user_id, text)
                return {"allowed": False, "reply": URGENT_REPLY, "guard": "urgent_route"}

    if CONFIG.get("rate_limit", True):
        now = time.time()
        key = f"{surface}:{user_id}"
        with _lock:
            times = [t for t in _rate_windows.get(key, []) if now - t < RATE_WINDOW_SECS]
            if len(times) >= RATE_LIMIT:
                log_block(surface, "rate_limit", user_id, text)
                return {"allowed": False, "reply": "Too many messages. Please wait a minute.", "guard": "rate_limit"}
            times.append(now)
            _rate_windows[key] = times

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

    return {"allowed": True, "reply": "", "guard": None}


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
            if is_locked_out(f"{surface}:{user_id}") or is_locked_out(f"name:{norm_p}"):
                log_block(surface, "lockout", user_id, p_name)
                return {"allowed": False, "reply": "Too many failed attempts. Please call the clinic.", "guard": "lockout"}

    return {"allowed": True, "reply": "", "guard": None}


def _fence_string(val: str) -> str:
    lines = str(val).splitlines()
    safe_lines = [ln for ln in lines if not _matches_injection(ln)]
    joined = " ".join(safe_lines).strip()
    return f"<patient_data>{joined}</patient_data>"


def screen_tool_result(surface: str, user_id: str, result: Any) -> Any:
    """Hook 3: fence patient-written strings in tool results before the LLM sees them."""
    if not CONFIG.get("fence", True):
        return result
    if isinstance(result, dict):
        out = {}
        for k, v in result.items():
            if k in ("patient_name", "name") and isinstance(v, str):
                out[k] = _fence_string(v)
            elif k == "appointments" and isinstance(v, list):
                out[k] = [screen_tool_result(surface, user_id, item) for item in v]
            else:
                out[k] = v
        return out
    if isinstance(result, str):
        if _matches_injection(result):
            return _fence_string(result)
        return result
    return result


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
