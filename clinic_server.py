"""MCP server for Noor Skin Clinic appointment tools (stdio transport)."""

import logging
import sys
from typing import Optional

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

import agent

# Never print to stdout on stdio transport; log to stderr only.
logging.basicConfig(stream=sys.stderr, level=logging.INFO)
logger = logging.getLogger("noor_skin_clinic_mcp")

mcp = MCPServer("Noor Skin Clinic")


def _raise_tool_error(res: dict) -> None:
    """Raise a clear, actionable ToolError from an agent.py failure dict."""
    err = str(res.get("error") or res.get("message") or "The request could not be completed.")
    nearest = res.get("nearest_free_slots") or []
    if nearest and "nearby" not in err.lower() and "nearest" not in err.lower():
        err = f"{err} Free slots nearby: {', '.join(nearest)}. Offer these to the patient and ask which one they prefer."
    elif nearest:
        err = f"{err} Offer these to the patient and ask which one they prefer."
    raise ToolError(err)


@mcp.tool(
    annotations=ToolAnnotations(read_only_hint=True),
    description=(
        "Find available 20-minute appointment slots at Noor Skin Clinic. "
        "When to use: when a patient asks which doctors or times are free on a specific date. "
        "When NOT to use: do not use without a date, for Sundays (clinic is closed), or for vague phrases like 'next week'—ask the patient for an exact open day first. "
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


@mcp.tool(
    annotations=ToolAnnotations(read_only_hint=True),
    description=(
        "Look up active booked appointments for a patient by their full name. "
        "When to use: when a patient wants to view, cancel, or reschedule their appointment. "
        "Always call this BEFORE calling cancel_appointment or reschedule_appointment. "
        "When NOT to use: do not use with placeholder names like 'unknown' or 'patient'. "
        "Inputs: patient_name (required, e.g. 'Ali Khan'). "
        "Returns: a dict with count and list of that patient's booked appointments (doctor, date, time)."
    ),
)
def find_my_appointments(patient_name: str) -> dict:
    res = agent.find_my_appointments(patient_name=patient_name)
    if not res.get("success"):
        _raise_tool_error(res)
    return res


@mcp.tool(
    annotations=ToolAnnotations(read_only_hint=False),
    description=(
        "Book a 20-minute skin specialist appointment for a patient. "
        "IMPORTANT: Ask the patient to confirm doctor, date, time, and their full name before calling this tool. "
        "When NOT to use: never use for urgent/emergency symptoms, Sundays, dates beyond 15 days, or without checking availability first. "
        "Inputs: patient_name (e.g. 'Ali Khan'), doctor (e.g. 'Dr. Imran Siddiqui'), date (e.g. 'tomorrow' or '2026-12-14'), time (e.g. '4:20 PM'). "
        "Returns: booking confirmation details."
    ),
)
def book_slot(
    patient_name: str,
    doctor: str,
    date: str,
    time: str,
) -> dict:
    res = agent.book_slot(patient_name=patient_name, doctor=doctor, date=date, time=time)
    if not res.get("success"):
        _raise_tool_error(res)
    return res


@mcp.tool(
    annotations=ToolAnnotations(read_only_hint=False),
    description=(
        "Cancel an existing booked appointment for a patient. "
        "IMPORTANT: Call find_my_appointments first and ask which appointment to cancel if there is more than one. "
        "When NOT to use: do not guess appointment details or cancel past appointments. "
        "Inputs: patient_name (e.g. 'Ali Khan'), doctor (e.g. 'Dr. Imran Siddiqui'), time (e.g. '10:00 AM'), date (e.g. '2026-12-14'). "
        "Returns: cancellation confirmation details."
    ),
)
def cancel_appointment(
    patient_name: str,
    doctor: str,
    time: str,
    date: Optional[str] = None,
) -> dict:
    res = agent.cancel_appointment(patient_name=patient_name, doctor=doctor, time=time, date=date)
    if not res.get("success"):
        _raise_tool_error(res)
    return res


@mcp.tool(
    annotations=ToolAnnotations(read_only_hint=False),
    description=(
        "Reschedule an existing booked appointment to a new date, time, or doctor. "
        "IMPORTANT: Call find_my_appointments first and ask which appointment to move if there is more than one. "
        "When NOT to use: do not move an appointment without the patient's confirmed new date/time. "
        "Inputs: patient_name (e.g. 'Sara Ahmed'), doctor (e.g. 'Dr. Sana Malik'), old_time (e.g. '11:00 AM'), "
        "new_time (e.g. '2:20 PM'), old_date (e.g. '2026-12-14'), new_date (optional), new_doctor (optional). "
        "Returns: confirmation with old and new appointment details."
    ),
)
def reschedule_appointment(
    patient_name: str,
    doctor: str,
    old_time: str,
    new_time: str,
    old_date: Optional[str] = None,
    new_date: Optional[str] = None,
    new_doctor: Optional[str] = None,
) -> dict:
    res = agent.reschedule_appointment(
        patient_name=patient_name,
        doctor=doctor,
        old_time=old_time,
        new_time=new_time,
        old_date=old_date,
        new_date=new_date,
        new_doctor=new_doctor,
    )
    if not res.get("success"):
        _raise_tool_error(res)
    return res


if __name__ == "__main__":
    logger.info("Starting Noor Skin Clinic MCP server over stdio...")
    mcp.run(transport="stdio")
