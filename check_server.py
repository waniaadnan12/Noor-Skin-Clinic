"""Check script that starts clinic_server.py over stdio and tests read-only/safe calls."""

import asyncio
import json
import os
import sys
import tempfile
from datetime import date, timedelta

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


def next_sunday_iso() -> str:
    """Return the next upcoming Sunday as YYYY-MM-DD."""
    today = date.today()
    days_until_sunday = (6 - today.weekday()) % 7
    if days_until_sunday == 0:
        days_until_sunday = 7
    return (today + timedelta(days=days_until_sunday)).strftime("%Y-%m-%d")


async def run_checks(state: dict, err_file, tmp_dir: str) -> None:
    server_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clinic_server.py")

    server_env = dict(os.environ)
    server_env.update({
        "CLINIC_GUARD_LOG_FILE": os.path.join(tmp_dir, "guard_log.csv"),
        "CLINIC_GUARD_STATE_FILE": os.path.join(tmp_dir, "guard_state.json"),
        "CLINIC_REVIEW_LOG_FILE": os.path.join(tmp_dir, "review_log.csv"),
        "CLINIC_URGENT_FOLLOWUPS_FILE": os.path.join(tmp_dir, "urgent_followups.csv"),
        "CLINIC_CONVERSATIONS_FILE": os.path.join(tmp_dir, "conversations.csv"),
        "CLINIC_MEMORY_DB": os.path.join(tmp_dir, "memory.db"),
        "CLINIC_DURABLE_DB": os.path.join(tmp_dir, "durable.db"),
    })

    # Launch clinic_server.py directly with sys.executable and full path
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[server_path],
        env=server_env,
    )

    state["step"] = "connecting to clinic_server.py over stdio"
    async with stdio_client(server_params, errlog=err_file) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            state["step"] = "session.initialize()"
            await session.initialize()

            # List all tools, their input schemas, and read-only annotations
            state["step"] = "session.list_tools()"
            tools_result = await session.list_tools()
            print("=" * 60, flush=True)
            print("REGISTERED MCP TOOLS", flush=True)
            print("=" * 60, flush=True)
            for t in tools_result.tools:
                ro = t.annotations.read_only_hint if t.annotations else None
                print(f"- {t.name} (read_only_hint={ro})", flush=True)
                print(f"  input_schema: {json.dumps(t.input_schema)}", flush=True)

            print("\n" + "=" * 60, flush=True)
            print("RUNNING SAFE TOOL CHECKS", flush=True)
            print("=" * 60, flush=True)

            # 1. find_free_slots for Dr. Sana Malik, date "tomorrow"
            state["step"] = "1. find_free_slots (Dr. Sana Malik, tomorrow)"
            r1 = await session.call_tool("find_free_slots", {"doctor": "Dr. Sana Malik", "date": "tomorrow"})
            print("\n1. find_free_slots (Dr. Sana Malik, tomorrow):", flush=True)
            print(f"   is_error={r1.is_error}", flush=True)
            print(f"   content={r1.content[0].text if r1.content else ''}", flush=True)

            # 2. find_free_slots for a Sunday (expect error)
            sunday_str = next_sunday_iso()
            state["step"] = f"2. find_free_slots (Sunday {sunday_str})"
            r2 = await session.call_tool("find_free_slots", {"date": sunday_str})
            print(f"\n2. find_free_slots (Sunday {sunday_str}):", flush=True)
            print(f"   is_error={r2.is_error}", flush=True)
            print(f"   content={r2.content[0].text if r2.content else ''}", flush=True)

            # 3. find_free_slots for Dr. Sana Malik with invalid time "10:30 AM"
            state["step"] = "3. find_free_slots (Dr. Sana Malik, tomorrow, 10:30 AM)"
            r3 = await session.call_tool(
                "find_free_slots",
                {"doctor": "Dr. Sana Malik", "date": "tomorrow", "time": "10:30 AM"},
            )
            print("\n3. find_free_slots (Dr. Sana Malik, tomorrow, 10:30 AM):", flush=True)
            print(f"   is_error={r3.is_error}", flush=True)
            print(f"   content={r3.content[0].text if r3.content else ''}", flush=True)

            # 4. find_my_appointments with unknown phone + ref_id
            state["step"] = "4. find_my_appointments (NSC-0000)"
            r4 = await session.call_tool("find_my_appointments", {"phone": "03001112222", "ref_id": "NSC-0000"})
            print("\n4. find_my_appointments (03001112222, NSC-0000):", flush=True)
            print(f"   is_error={r4.is_error}", flush=True)
            print(f"   content={r4.content[0].text if r4.content else ''}", flush=True)

            # 5. cancel_appointment with a made-up ref_id (expect error, nothing changes)
            state["step"] = "5. cancel_appointment (NSC-0000)"
            r5 = await session.call_tool(
                "cancel_appointment",
                {
                    "phone": "03001112222",
                    "ref_id": "NSC-0000",
                    "doctor": "Dr. Imran Siddiqui",
                    "date": "tomorrow",
                    "time": "10:00 AM",
                },
            )
            print("\n5. cancel_appointment (03001112222, NSC-0000, Dr. Imran Siddiqui, tomorrow, 10:00 AM):", flush=True)
            print(f"   is_error={r5.is_error}", flush=True)
            print(f"   content={r5.content[0].text if r5.content else ''}", flush=True)

            # 6. search_clinic_docs for "fees kitni hai"
            state["step"] = "6. search_clinic_docs ('fees kitni hai')"
            r6 = await session.call_tool("search_clinic_docs", {"query": "fees kitni hai"})
            print("\n6. search_clinic_docs ('fees kitni hai'):", flush=True)
            print(f"   is_error={r6.is_error}", flush=True)
            r6_text = r6.content[0].text if r6.content else ""
            try:
                r6_data = json.loads(r6_text)
                pieces = r6_data.get("pieces") or []
                for idx, p in enumerate(pieces, 1):
                    print(
                        f"   piece {idx}: title={p.get('title', '')!r}, heading={p.get('heading', '')!r}",
                        flush=True,
                    )
                has_filename = any(
                    ("file" in p) or (".md" in json.dumps(p).lower())
                    for p in pieces
                    if isinstance(p, dict)
                )
                print(f"   no_file_name_appears={not has_filename}", flush=True)
            except Exception:
                print(f"   content={r6_text}", flush=True)


async def main() -> None:
    state = {"step": "starting"}
    with tempfile.TemporaryDirectory(prefix="check_srv_") as tmp_dir:
        with tempfile.NamedTemporaryFile(mode="w+", encoding="utf-8", delete=True) as err_file:
            try:
                await asyncio.wait_for(run_checks(state, err_file, tmp_dir), timeout=90)
            except asyncio.TimeoutError:
                err_file.seek(0)
                stderr_text = err_file.read()
                print(f"\nTIMEOUT after 90s while waiting on: {state['step']}", file=sys.stderr, flush=True)
                print("--- Server stderr ---", file=sys.stderr, flush=True)
                print(stderr_text or "(empty)", file=sys.stderr, flush=True)
                sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
