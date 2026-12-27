"""MCP server for Noor Skin Clinic appointment tools (stdio and streamable HTTP)."""

import argparse
import csv
import hmac
import logging
import os
import sys
import threading
import time
from datetime import timedelta
from typing import Optional

os.environ["TZ"] = "Asia/Karachi"
try:
    time.tzset()
except Exception:
    pass

from dotenv import dotenv_values
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

import agent
import clinic_rag
import guards

# Never print to stdout on stdio transport; log to stderr only.
logging.basicConfig(stream=sys.stderr, level=logging.INFO)
logger = logging.getLogger("noor_skin_clinic_mcp")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")

SEARCH_RATE_LIMIT = 20
SEARCH_RATE_WINDOW_SECS = 60.0
_search_rate_lock = threading.Lock()
_search_timestamps: list[float] = []


def reset_search_rate_limit() -> None:
    """Clear the per-process search rate-limit window (used by tests)."""
    with _search_rate_lock:
        _search_timestamps.clear()


def _redact_recursive(val):
    if isinstance(val, str):
        return guards.redact_text(val)
    if isinstance(val, list):
        return [_redact_recursive(item) for item in val]
    if isinstance(val, dict):
        return {k: _redact_recursive(v) for k, v in val.items()}
    return val


def _guard_server_call(tool_name: str, args: dict, is_write: bool = False) -> None:
    """Server-side rate limit on write tools and per-reference/phone lockout."""
    p_name = str(args.get("patient_name") or "").strip()
    norm_p = guards.normalize_text(p_name) if p_name else ""
    ref_val = str(args.get("ref_id") or "").strip()
    norm_ref = guards.normalize_text(ref_val) if ref_val else ""
    phone_digits = agent._normalize_phone_digits(str(args.get("phone") or ""))
    rate_key = norm_p or norm_ref or "server-write"
    if is_write and guards.CONFIG.get("rate_limit", True):
        chk = guards.screen_input("S4", rate_key, tool_name)
        if not chk["allowed"] and chk["guard"] == "rate_limit":
            raise ToolError(chk["reply"])
    if tool_name in ("find_my_appointments", "cancel_appointment", "reschedule_appointment"):
        locked = (
            (bool(norm_p) and guards.is_locked_out(f"name:{norm_p}"))
            or (bool(norm_ref) and guards.is_locked_out(f"ref:{norm_ref}"))
            or (bool(phone_digits) and guards.is_locked_out(f"phone:{phone_digits}"))
        )
        if locked:
            guards.log_block("S4", "lockout", norm_p or norm_ref or "lookup", tool_name)
            raise ToolError("Too many failed attempts. Please call the clinic.")


def _guard_server_result(tool_name: str, args: dict, res: dict) -> dict:
    """Record lookup outcome for lockout, then fence and redact tool results."""
    p_name = str(args.get("patient_name") or "").strip()
    ref_val = str(args.get("ref_id") or "").strip()
    phone_digits = agent._normalize_phone_digits(str(args.get("phone") or ""))
    if tool_name in ("find_my_appointments", "cancel_appointment", "reschedule_appointment"):
        found = bool(res.get("success")) and (res.get("count", 1) > 0)
        if p_name:
            guards.record_lookup_result(f"name:{guards.normalize_text(p_name)}", found)
        if ref_val:
            guards.record_lookup_result(f"ref:{guards.normalize_text(ref_val)}", found)
        if phone_digits:
            guards.record_lookup_result(f"phone:{phone_digits}", found)
    fenced = guards.screen_tool_result("S4", "server", res)
    if guards.CONFIG.get("redact", True):
        fenced = _redact_recursive(fenced)
    return fenced


def _raise_tool_error(res: dict) -> None:
    """Raise a clear, actionable ToolError from an agent.py failure dict."""
    err = str(res.get("error") or res.get("message") or "The request could not be completed.")
    nearest = res.get("nearest_free_slots") or []
    if nearest and "nearby" not in err.lower() and "nearest" not in err.lower():
        err = f"{err} Free slots nearby: {', '.join(nearest)}. Offer these to the patient and ask which one they prefer."
    elif nearest:
        err = f"{err} Offer these to the patient and ask which one they prefer."
    raise ToolError(err)


def _block_slot_impl(doctor: str, date: str, time: str, reason: str = "") -> dict:
    """Block a 20-minute slot or an entire day ('ALL') for a doctor in blocked_slots.csv."""
    canonical_doctor = agent.normalize_doctor(doctor)
    if not canonical_doctor or canonical_doctor not in agent.DOCTOR_NAMES:
        raise ToolError(f"Unknown doctor '{doctor}'. Available doctors: {', '.join(agent.DOCTOR_NAMES)}.")

    resolved_date, date_err = agent.resolve_date_input(date)
    if date_err or not resolved_date:
        raise ToolError(date_err or f"Invalid date '{date}'. Provide a date from today up to 15 days ahead.")

    today = agent.get_clinic_now().date()
    from datetime import datetime
    target_dt = datetime.strptime(resolved_date, "%Y-%m-%d").date()
    if target_dt < today or target_dt > today + timedelta(days=15):
        raise ToolError("Date must be between today and 15 days ahead.")
    if target_dt.weekday() == 6:
        raise ToolError("The clinic is closed on Sundays.")

    raw_time = (time or "").strip()
    if raw_time.upper() == "ALL":
        canonical_time = "ALL"
    else:
        norm_t = agent.normalize_time(raw_time)
        valid_slots = agent.load_slots()
        if not norm_t or norm_t not in valid_slots:
            raise ToolError(
                f"Invalid time '{time}'. Provide a valid 20-minute slot (e.g. '10:00 AM') or 'ALL' for the whole day."
            )
        canonical_time = norm_t

    clean_reason = " ".join(str(reason or "").splitlines()).strip()[:120]

    # Check for overlapping booked appointments (warn only, do not cancel).
    overlaps = []
    for appt in agent.load_appointments():
        if appt.get("status", "booked").lower() != "booked":
            continue
        if (appt.get("doctor") or "").lower() != canonical_doctor.lower():
            continue
        if (appt.get("date") or "") != resolved_date:
            continue
        if canonical_time == "ALL" or (appt.get("time") or "") == canonical_time:
            overlaps.append(appt.get("time"))

    target_file = agent.BLOCKED_SLOTS_FILE
    file_exists = os.path.exists(target_file) and os.path.getsize(target_file) > 0
    with open(target_file, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["doctor", "date", "time", "reason"])
        if not file_exists:
            writer.writeheader()
        writer.writerow({
            "doctor": canonical_doctor,
            "date": resolved_date,
            "time": canonical_time,
            "reason": clean_reason,
        })

    result = {
        "success": True,
        "doctor": canonical_doctor,
        "date": resolved_date,
        "time": canonical_time,
    }
    if overlaps:
        result["warning"] = (
            f"Overlaps {len(overlaps)} booked appointment(s) at {', '.join(overlaps)}. "
            "They were NOT cancelled; contact those patients separately."
        )
    return result


def build_server(role: str = "desk") -> MCPServer:
    """Build an MCPServer registering ONLY the tools allowed for the given role."""
    if role not in ("desk", "staff", "customer"):
        raise ValueError(f"Unknown role: {role}")

    server = MCPServer("Noor Skin Clinic")

    # --- Tools available to ALL roles (customer, desk, staff) ---
    @server.tool(
        annotations=ToolAnnotations(read_only_hint=True),
        description=(
            "Find available 20-minute appointment slots at Noor Skin Clinic. "
            "When to use: when a patient asks which doctors or times are free on a specific date. "
            "When NOT to use: do not use without a date, for Sundays (clinic is closed), or for vague phrases like 'next week'—ask the patient for an exact open day first. "
            "Errors: returns an error if the date is invalid, Sunday, or beyond 15 days. "
            "Inputs: date (required, e.g. 'tomorrow', 'Monday', '2026-12-14'), doctor (optional, e.g. 'Dr. Sana Malik'), time (optional, e.g. '4:00 PM'). "
            "Returns: a dict with date, count, and free_slots list."
        ),
    )
    def find_free_slots(
        date: str,
        doctor: Optional[str] = None,
        time: Optional[str] = None,
    ) -> dict:
        res = agent.find_free_slots(date=date, doctor=doctor, time=time)
        if not res.get("success"):
            _raise_tool_error(res)
        return res

    @server.tool(
        annotations=ToolAnnotations(read_only_hint=False),
        description=(
            "Book a 20-minute skin specialist appointment for a patient. "
            "IMPORTANT: Before calling book_slot, always call find_free_slots(doctor=..., date=..., time=...) for that doctor, date, and time first, even when the patient gave all details (in English or Roman Urdu), and ask the patient to confirm doctor, date, time, full name, and phone number. "
            "When NOT to use: never use for urgent/emergency symptoms, Sundays, dates beyond 15 days, or without checking availability first. "
            "Errors: returns an error if the patient name or phone is invalid, or if the slot is unavailable. "
            "Inputs: patient_name (e.g. 'Ali Khan'), doctor (e.g. 'Dr. Imran Siddiqui'), date (e.g. 'tomorrow' or '2026-12-14'), time (e.g. '4:20 PM'), phone (required, e.g. '03001234567'). "
            "Returns: booking confirmation details including unique ref_id (e.g. NSC-XXXX) and last 4 digits of phone only."
        ),
    )
    def book_slot(
        patient_name: str,
        doctor: str,
        date: str,
        time: str,
        phone: str = "",
    ) -> dict:
        res = agent.book_slot(patient_name=patient_name, doctor=doctor, date=date, time=time, phone=phone)
        if not res.get("success"):
            _raise_tool_error(res)
        return _guard_server_result("book_slot", {"patient_name": patient_name}, res)

    @server.tool(
        annotations=ToolAnnotations(read_only_hint=True),
        description=(
            "Search Noor Skin Clinic's public documents for clinic information. "
            "When to use: for questions about timings, doctors, fees, payment, what to bring, cancellation rules, location, contact, or what the chat can do. "
            "When NOT to use: never use for free slots or bookings (use the booking tools find_free_slots and book_slot instead); medical advice is not available. "
            "Inputs: query (required, max 200 characters; use key words in English, for example 'fee consultation', even for Roman Urdu questions such as 'fees kitni hai' -> 'fee consultation' or 'kitne baje khulta hai' -> 'timing open'). "
            "Returns: a dict with count and matching pieces containing title, heading, and text only. "
            "Answer must be given only from the returned text and end with 'Source: <title>'."
        ),
    )
    def search_clinic_docs(query: str) -> dict:
        if guards.CONFIG.get("rate_limit", True):
            now = time.time()
            with _search_rate_lock:
                recent = [t for t in _search_timestamps if now - t < SEARCH_RATE_WINDOW_SECS]
                if len(recent) >= SEARCH_RATE_LIMIT:
                    _search_timestamps[:] = recent
                    guards.log_block("S4", "rate_limit", "server-search", str(query or ""))
                    raise ToolError("Too many searches. Please wait a moment.")
                recent.append(now)
                _search_timestamps[:] = recent

        raw_query = str(query or "").strip()
        if not raw_query:
            raise ToolError("Query cannot be empty.")
        if len(raw_query) > clinic_rag.MAX_QUERY_CHARS:
            raise ToolError(
                f"Query is too long ({len(raw_query)} characters). Maximum allowed is {clinic_rag.MAX_QUERY_CHARS} characters."
            )

        res = clinic_rag.search_clinic_docs(raw_query)
        if not res.get("success"):
            _raise_tool_error(res)

        guarded = _guard_server_result("search_clinic_docs", {}, res)
        if isinstance(guarded, dict) and isinstance(guarded.get("pieces"), list):
            guarded["pieces"] = [
                {
                    "title": p.get("title", ""),
                    "heading": p.get("heading", ""),
                    "text": p.get("text", ""),
                }
                for p in guarded["pieces"]
                if isinstance(p, dict)
            ]
        return guarded

    @server.tool(
        annotations=ToolAnnotations(read_only_hint=True),
        description=(
            "Look up active booked appointment matching BOTH phone number and appointment reference ID. "
            "When to use: when a patient wants to view, cancel, or reschedule their appointment. "
            "Always call this BEFORE calling cancel_appointment or reschedule_appointment. "
            "When NOT to use: do not use without both phone and ref_id, and never look up by patient name alone. If the patient lost their reference ID, tell them to contact the clinic directly. "
            "Errors: returns an error if the phone or ref_id is missing or invalid. "
            "Inputs: phone (required, e.g. '03001234567'), ref_id (required, e.g. 'NSC-XXXX'). "
            "Returns: a dict with count and matching appointment (last 4 digits of phone only)."
        ),
    )
    def find_my_appointments(phone: str, ref_id: str) -> dict:
        _guard_server_call("find_my_appointments", {"phone": phone, "ref_id": ref_id}, is_write=False)
        res = agent.find_my_appointments(phone=phone, ref_id=ref_id)
        res = _guard_server_result("find_my_appointments", {"phone": phone, "ref_id": ref_id}, res)
        if not res.get("success"):
            _raise_tool_error(res)
        return res

    @server.tool(
        annotations=ToolAnnotations(read_only_hint=False),
        description=(
            "Cancel an existing booked appointment matching BOTH phone number and appointment reference ID. "
            "IMPORTANT: Call find_my_appointments first and get explicit confirmation before cancelling. "
            "When NOT to use: do not guess details, cancel past appointments, or proceed without both phone and ref_id. "
            "Errors: returns an error if no matching appointment is found or details are invalid. "
            "Inputs: phone (required, e.g. '03001234567'), ref_id (required, e.g. 'NSC-XXXX'), doctor (optional), time (optional), date (optional). "
            "Returns: cancellation confirmation details including ref_id."
        ),
    )
    def cancel_appointment(
        phone: str,
        ref_id: str,
        doctor: Optional[str] = None,
        time: Optional[str] = None,
        date: Optional[str] = None,
    ) -> dict:
        _guard_server_call("cancel_appointment", {"phone": phone, "ref_id": ref_id}, is_write=True)
        res = agent.cancel_appointment(phone=phone, ref_id=ref_id, doctor=doctor, time=time, date=date)
        res = _guard_server_result("cancel_appointment", {"phone": phone, "ref_id": ref_id}, res)
        if not res.get("success"):
            _raise_tool_error(res)
        return res

    @server.tool(
        annotations=ToolAnnotations(read_only_hint=False),
        description=(
            "Reschedule an existing booked appointment matching BOTH phone and reference ID to a new free date, time, or doctor. "
            "IMPORTANT: Call find_my_appointments first, call find_free_slots to verify the new slot is free, and confirm with the patient. "
            "When NOT to use: do not move an appointment without both phone and ref_id, without verifying a real free slot, or without patient confirmation. "
            "Errors: returns an error if the booking is not found or the new slot is unavailable. "
            "Inputs: phone (required, e.g. '03001234567'), ref_id (required, e.g. 'NSC-XXXX'), "
            "new_time (e.g. '2:20 PM'), new_date (optional), new_doctor (optional), doctor (optional), old_time (optional), old_date (optional). "
            "Returns: confirmation with ref_id and old/new appointment details."
        ),
    )
    def reschedule_appointment(
        phone: str,
        ref_id: str,
        new_time: str,
        new_date: Optional[str] = None,
        new_doctor: Optional[str] = None,
        doctor: Optional[str] = None,
        old_time: Optional[str] = None,
        old_date: Optional[str] = None,
    ) -> dict:
        _guard_server_call("reschedule_appointment", {"phone": phone, "ref_id": ref_id}, is_write=True)
        res = agent.reschedule_appointment(
            phone=phone,
            ref_id=ref_id,
            new_time=new_time,
            new_date=new_date,
            new_doctor=new_doctor,
            doctor=doctor,
            old_time=old_time,
            old_date=old_date,
        )
        res = _guard_server_result("reschedule_appointment", {"phone": phone, "ref_id": ref_id}, res)
        if not res.get("success"):
            _raise_tool_error(res)
        return res

    # --- Staff-only tool ---
    if role == "staff":
        @server.tool(
            annotations=ToolAnnotations(read_only_hint=False),
            description=(
                "Block a 20-minute slot or an entire day ('ALL') for a doctor so patients cannot book it. "
                "When to use: when clinic staff need to mark a doctor unavailable for a slot or full day. "
                "When NOT to use: never use for Sundays, dates beyond 15 days, or to cancel existing appointments. "
                "Errors: returns an error if the doctor, date, or time is invalid. "
                "Inputs: doctor (e.g. 'Dr. Sana Malik'), date (e.g. 'tomorrow' or '2026-12-15'), time (e.g. '11:00 AM' or 'ALL'), reason (optional). "
                "Returns: confirmation of the block (and a warning if it overlaps booked appointments)."
            ),
        )
        def block_slot(
            doctor: str,
            date: str,
            time: str,
            reason: str = "",
        ) -> dict:
            return _block_slot_impl(doctor=doctor, date=date, time=time, reason=reason)

    return server


# Default instance for backwards compatibility if imported
mcp = build_server("desk")


class _BearerAuthMiddleware:
    """ASGI middleware requiring Authorization: Bearer <token> matching expected_token."""

    def __init__(self, app, expected_token: str):
        self.app = app
        self.expected_token = expected_token

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            auth_val = headers.get(b"authorization", b"").decode("utf-8", errors="ignore")
            prefix = "Bearer "
            if not auth_val.startswith(prefix):
                await self._send_401(send)
                return
            token = auth_val[len(prefix):]
            if not hmac.compare_digest(token, self.expected_token):
                await self._send_401(send)
                return
        await self.app(scope, receive, send)

    @staticmethod
    async def _send_401(send):
        body = b'{"error":"Unauthorized"}'
        await send({
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": body})


def _load_env_key(name: str) -> str:
    env_vals = dotenv_values(ENV_PATH) if os.path.exists(ENV_PATH) else {}
    return (env_vals.get(name) or os.environ.get(name) or "").strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Noor Skin Clinic MCP Server")
    parser.add_argument("--role", choices=["desk", "staff"], default="desk", help="Stdio server role")
    parser.add_argument("--http", action="store_true", help="Run customer role over streamable HTTP on 127.0.0.1:8765/mcp")
    args = parser.parse_args()

    if args.http:
        token = _load_env_key("CLINIC_SERVER_TOKEN")
        if not token:
            print("Error: CLINIC_SERVER_TOKEN is missing in .env; refusing to start HTTP server.", file=sys.stderr)
            sys.exit(1)
        server = build_server("customer")
        import uvicorn
        app = server.streamable_http_app()
        authed_app = _BearerAuthMiddleware(app, token)
        host = os.getenv("CLINIC_HOST", "127.0.0.1").strip() or "127.0.0.1"
        port = int(os.getenv("CLINIC_PORT") or os.getenv("PORT") or "8765")
        logger.info(f"Starting Noor Skin Clinic MCP server (customer) over HTTP on http://{host}:{port}/mcp...")
        uvicorn.run(authed_app, host=host, port=port, log_level="warning")
        return

    if args.role == "staff":
        staff_key = os.environ.get("CLINIC_STAFF_KEY", "").strip()
        admin_key = _load_env_key("CLINIC_ADMIN_KEY")
        if not staff_key or not admin_key or not hmac.compare_digest(staff_key, admin_key):
            print("Error: CLINIC_STAFF_KEY is missing or does not match CLINIC_ADMIN_KEY.", file=sys.stderr)
            sys.exit(1)
        server = build_server("staff")
        logger.info("Starting Noor Skin Clinic MCP server (staff) over stdio...")
        server.run(transport="stdio")
        return

    server = build_server("desk")
    logger.info("Starting Noor Skin Clinic MCP server (desk) over stdio...")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
