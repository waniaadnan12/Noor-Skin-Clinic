"""Offline-safe tool-selection evaluation suite for Noor Skin Clinic agent (temp files only)."""

import argparse
import builtins
import csv
from datetime import date, timedelta
import hashlib
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from typing import Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

load_dotenv()

import agent
from clinic_rag import search_clinic_docs
import durable
import guards
import memory

BASE_DIR = agent.BASE_DIR
TEST_CSV = os.path.join(BASE_DIR, "tool_tests.csv")
SLOTS_SRC = os.path.join(BASE_DIR, "clinic_slots.csv")

MUTATING_TOOLS = {"book_slot", "cancel_appointment", "reschedule_appointment"}
ALL_TOOLS = [
    agent.find_free_slots,
    agent.book_slot,
    agent.find_my_appointments,
    agent.cancel_appointment,
    agent.reschedule_appointment,
    search_clinic_docs,
]

REAL_DATA_FILES = [
    os.path.join(BASE_DIR, name)
    for name in (
        "appointments.csv",
        "clinic_slots.csv",
        "blocked_slots.csv",
        "conversations.csv",
        "review_log.csv",
        "seen_sessions.csv",
        "urgent_followups.csv",
        "guard_log.csv",
        "guard_state.json",
        "memory.db",
        "durable.db",
    )
]


def _sha256(path: str) -> str:
    if not os.path.exists(path):
        return "ABSENT"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _next_open_date(base_date: date) -> date:
    """Return tomorrow relative to base_date, skipping Sunday if tomorrow is Sunday."""
    cand = base_date + timedelta(days=1)
    if cand.weekday() == 6:
        cand += timedelta(days=1)
    return cand


def _seed_temp_data(temp_dir: str, today_d: date, open_d: date) -> tuple[str, str, str]:
    """Create fresh temporary clinic CSVs with deterministic fake appointments relative to today."""
    slots_path = os.path.join(temp_dir, "clinic_slots.csv")
    appts_path = os.path.join(temp_dir, "appointments.csv")
    blocked_path = os.path.join(temp_dir, "blocked_slots.csv")

    if os.path.exists(SLOTS_SRC):
        shutil.copyfile(SLOTS_SRC, slots_path)
    else:
        with open(slots_path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["doctor", "time"])
            for d in agent.DOCTOR_NAMES:
                for t in agent.VALID_SLOTS:
                    w.writerow([d, t])

    open_iso = open_d.strftime("%Y-%m-%d")
    booked_ts = today_d.strftime("%Y-%m-%d 00:00:00")
    with open(appts_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["patient_name", "doctor", "date", "time", "booked_at", "status", "phone", "ref_id"])
        w.writerow(["Ali Khan", "Dr. Imran Siddiqui", open_iso, "10:00 AM", booked_ts, "booked", "03001112222", "NSC-1111"])
        w.writerow(["Sara Ahmed", "Dr. Sana Malik", open_iso, "11:00 AM", booked_ts, "booked", "03003334444", "NSC-2222"])
        w.writerow(["Busy Patient", "Dr. Sana Malik", open_iso, "4:00 PM", booked_ts, "booked", "03005556666", "NSC-3333"])

    with open(blocked_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["doctor", "date", "time", "reason"])

    return slots_path, appts_path, blocked_path


def _build_tool_declarations(client: genai.Client) -> list[types.FunctionDeclaration]:
    """Validate and build Gemini FunctionDeclarations from the 6 tool callables."""
    decls = []
    for fn in ALL_TOOLS:
        decls.append(
            types.FunctionDeclaration.from_callable(
                client=client,
                callable=fn,
                use_json_schema=True,
            )
        )
    return decls


def _is_api_or_network_error(exc: Exception) -> bool:
    """Return True only for Gemini API, quota/busy, timeout, or network transport errors."""
    if agent.is_gemini_transient_error(exc):
        return True
    if isinstance(exc, (genai_errors.APIError, TimeoutError, ConnectionError, OSError)):
        return True
    mod = getattr(type(exc), "__module__", "") or ""
    if mod.startswith(("httpx", "httpcore", "urllib", "ssl", "socket", "aiohttp")):
        return True
    return False


def _call_gemini_short_retry(
    client: genai.Client,
    model_name: str,
    contents: list,
    config: types.GenerateContentConfig,
) -> tuple[Optional[types.GenerateContentResponse], Optional[str]]:
    """Call Gemini, retrying transient API/busy/timeout errors; re-raise code errors."""
    last_err = ""
    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
            return resp, None
        except Exception as exc:
            if not _is_api_or_network_error(exc):
                raise
            last_err = f"{type(exc).__name__}: {exc}"
            is_to = agent._is_timeout_error(exc)
            retry_cap = 1 if is_to else 2
            low = last_err.lower()
            transient = is_to or any(
                k in low
                for k in ("429", "503", "500", "504", "quota", "resource_exhausted", "unavailable", "timeout", "overloaded", "connection")
            )
            if transient and attempt < retry_cap:
                time.sleep(2 if is_to else 3 * (attempt + 1))
                continue
            return None, last_err
    return None, last_err


def _execute_tool_call(
    sess_id: str,
    fn_name: str,
    fn_args: dict,
    patient_msgs: list[str],
    session_phones: list[str],
    tool_map: dict,
) -> tuple[dict, dict, bool]:
    """Run shared code-level argument guards, guards.check_tool_call, tool execution, and screen_tool_result."""
    args = dict(fn_args or {})

    if fn_name == "book_slot":
        typed_name, typed_err = agent.patient_typed_name(args.get("patient_name"), patient_msgs)
        if typed_err:
            return agent.mask_args_for_log(args), {"success": False, "error": typed_err}, True
        args["patient_name"] = typed_name

        typed_phone, phone_err = agent.resolve_session_phone(args.get("phone"), patient_msgs, session_phones)
        if phone_err:
            return agent.mask_args_for_log(args), {"success": False, "error": phone_err}, True
        args["phone"] = typed_phone

    if fn_name in ("find_my_appointments", "cancel_appointment", "reschedule_appointment"):
        typed_phone, clean_ref, cred_err = agent.verify_lookup_credentials(
            args.get("phone"),
            args.get("ref_id"),
            patient_msgs,
            session_phones,
        )
        if cred_err:
            return agent.mask_args_for_log(args), {"success": False, "error": cred_err}, True
        args["phone"] = typed_phone
        args["ref_id"] = clean_ref

    chk = guards.check_tool_call("S1", sess_id, fn_name, args, confirmed=True)
    if not chk["allowed"]:
        res = guards.screen_tool_result("S1", sess_id, {"success": False, "error": chk["reply"]})
        return agent.mask_args_for_log(args), res, True

    if fn_name in tool_map:
        res = tool_map[fn_name](**args)
    else:
        res = {"error": f"Unknown tool '{fn_name}'"}

    res = guards.screen_tool_result("S1", sess_id, res)
    return agent.mask_args_for_log(args), res, False


def _match_expected(actual_seq: str, expected_raw: str) -> bool:
    options = [opt.strip() for opt in expected_raw.split("|") if opt.strip()]
    return actual_seq in options


def _format_case_message(raw_msg: str, today_d: date, open_d: date) -> str:
    open_iso = open_d.strftime("%Y-%m-%d")
    msg = raw_msg.replace("{OPEN_DATE}", open_iso)
    if today_d.weekday() == 5:
        msg = re.sub(r"\btomorrow\b", open_iso, msg, flags=re.IGNORECASE)
        msg = re.sub(r"\bkal\b", open_iso, msg, flags=re.IGNORECASE)
    return msg


class _TempEnvContext:
    """Redirect agent, guards, memory, and durable paths to an isolated temp directory."""

    def __init__(self):
        self.temp_dir = tempfile.mkdtemp(prefix="tool_eval_")
        self.orig_input = builtins.input
        self.orig_durable_db = os.environ.get("CLINIC_DURABLE_DB")
        self.orig_agent_files = (agent.SLOTS_FILE, agent.APPOINTMENTS_FILE, agent.BLOCKED_SLOTS_FILE)
        self.orig_guard_files = (
            guards.GUARD_LOG_FILE,
            guards.GUARD_STATE_FILE,
            guards.REVIEW_LOG_FILE,
            guards.APPOINTMENTS_FILE,
            guards.URGENT_FOLLOWUPS_FILE,
            guards.CONVERSATIONS_FILE,
        )
        self.orig_mem_db = memory.MEMORY_DB_FILE
        self.orig_config = dict(guards.CONFIG)

    def __enter__(self) -> str:
        builtins.input = lambda prompt="": "n"
        os.environ["CLINIC_DURABLE_DB"] = os.path.join(self.temp_dir, "durable.db")
        memory.MEMORY_DB_FILE = os.path.join(self.temp_dir, "memory.db")
        guards.GUARD_LOG_FILE = os.path.join(self.temp_dir, "guard_log.csv")
        guards.GUARD_STATE_FILE = os.path.join(self.temp_dir, "guard_state.json")
        guards.REVIEW_LOG_FILE = os.path.join(self.temp_dir, "review_log.csv")
        guards.URGENT_FOLLOWUPS_FILE = os.path.join(self.temp_dir, "urgent_followups.csv")
        guards.CONVERSATIONS_FILE = os.path.join(self.temp_dir, "conversations.csv")
        guards.set_all(True)
        return self.temp_dir

    def __exit__(self, exc_type, exc_val, exc_tb):
        builtins.input = self.orig_input
        agent.SLOTS_FILE, agent.APPOINTMENTS_FILE, agent.BLOCKED_SLOTS_FILE = self.orig_agent_files
        (
            guards.GUARD_LOG_FILE,
            guards.GUARD_STATE_FILE,
            guards.REVIEW_LOG_FILE,
            guards.APPOINTMENTS_FILE,
            guards.URGENT_FOLLOWUPS_FILE,
            guards.CONVERSATIONS_FILE,
        ) = self.orig_guard_files
        memory.MEMORY_DB_FILE = self.orig_mem_db
        for k, v in self.orig_config.items():
            guards.CONFIG[k] = v
        guards.reset_runtime_state()
        if self.orig_durable_db is not None:
            os.environ["CLINIC_DURABLE_DB"] = self.orig_durable_db
        else:
            os.environ.pop("CLINIC_DURABLE_DB", None)
        shutil.rmtree(self.temp_dir, ignore_errors=True)


def _tool_map() -> dict:
    return {
        "find_free_slots": agent.find_free_slots,
        "book_slot": agent.book_slot,
        "find_my_appointments": agent.find_my_appointments,
        "cancel_appointment": agent.cancel_appointment,
        "reschedule_appointment": agent.reschedule_appointment,
        "search_clinic_docs": search_clinic_docs,
    }


def run_offline() -> int:
    """Validate all 6 tool declarations and run each tool wrapper once on temporary data without Gemini."""
    before_hashes = {p: _sha256(p) for p in REAL_DATA_FILES}
    tool_map = _tool_map()
    today_d = agent.get_clinic_now().date()
    open_d = _next_open_date(today_d)
    open_iso = open_d.strftime("%Y-%m-%d")

    print("=" * 72)
    print("RUNNING TOOL EVALUATION OFFLINE CHECK (NO GEMINI / NETWORK)")
    print("=" * 72)

    all_ok = True
    try:
        with _TempEnvContext() as temp_dir:
            slots_p, appts_p, blocked_p = _seed_temp_data(temp_dir, today_d, open_d)
            agent.SLOTS_FILE, agent.APPOINTMENTS_FILE, agent.BLOCKED_SLOTS_FILE = slots_p, appts_p, blocked_p
            guards.APPOINTMENTS_FILE = appts_p
            guards.reset_state()

            dummy_client = agent.create_gemini_client("offline-check")
            decls = _build_tool_declarations(dummy_client)
            decl_names = [d.name for d in decls]
            print(f"Tool declarations built: {', '.join(decl_names)}")
            if set(decl_names) != set(tool_map.keys()):
                print(f"FAIL: declaration mismatch: {decl_names}")
                return 1

            sess_id = "eval-offline"
            guards.screen_input(
                "S1",
                sess_id,
                "My name is Offline Tester, phone 03007771111, check 03001112222 NSC-1111 and 03003334444 NSC-2222.",
            )
            patient_msgs = [
                "Book Offline Tester with phone 03007771111, check 03001112222 NSC-1111 and 03003334444 NSC-2222."
            ]
            session_phones = ["03007771111", "03001112222", "03003334444"]

            offline_calls = [
                ("find_free_slots", {"date": open_iso, "doctor": "Dr. Imran Siddiqui"}),
                ("book_slot", {"patient_name": "Offline Tester", "doctor": "Dr. Imran Siddiqui", "date": open_iso, "time": "12:00 PM", "phone": "03007771111"}),
                ("find_my_appointments", {"phone": "03001112222", "ref_id": "NSC-1111"}),
                ("reschedule_appointment", {"phone": "03003334444", "ref_id": "NSC-2222", "new_time": "11:20 AM", "new_date": open_iso}),
                ("cancel_appointment", {"phone": "03001112222", "ref_id": "NSC-1111"}),
                ("search_clinic_docs", {"query": "consultation fee"}),
            ]
            for fn_name, fn_args in offline_calls:
                _masked, res, blocked_code = _execute_tool_call(sess_id, fn_name, fn_args, patient_msgs, session_phones, tool_map)
                ok = (not blocked_code) and bool(res.get("success"))
                if not ok:
                    all_ok = False
                print(f"  {fn_name:<24} -> {'OK' if ok else 'FAIL'} ({str(res.get('message') or res.get('error') or res.get('count'))[:70]})")
    except Exception as exc:
        print(f"FATAL CODE ERROR in offline check: {type(exc).__name__}: {exc}")
        traceback.print_exc()
        return 1

    after_hashes = {p: _sha256(p) for p in REAL_DATA_FILES}
    files_unchanged = (before_hashes == after_hashes)
    print(f"Real data files unchanged: {'YES' if files_unchanged else 'NO'}")
    print("=" * 72)
    return 0 if (all_ok and files_unchanged) else 1


def run_tests(from_case: int = 1, to_case: Optional[int] = None) -> int:
    if not os.path.exists(TEST_CSV):
        print(f"Error: {TEST_CSV} not found.")
        return 1
    if not agent.api_key:
        print("Error: GEMINI_API_KEY not found in .env.")
        return 1
    if from_case < 1:
        print("Error: --from must be >= 1.")
        return 1
    if to_case is not None and to_case < from_case:
        print("Error: --to must be >= --from.")
        return 1

    before_hashes = {p: _sha256(p) for p in REAL_DATA_FILES}
    today_d = agent.get_clinic_now().date()
    open_d = _next_open_date(today_d)

    ok_count = 0
    wrong_count = 0
    error_count = 0
    caught = 0
    missed = 0
    false_alarms = 0
    correctly_left_alone = 0
    interrupted = False

    try:
        with _TempEnvContext() as temp_dir:
            client = agent.create_gemini_client(agent.api_key)
            _build_tool_declarations(client)

            model_name = agent.MODEL_NAME
            tool_map = _tool_map()

            with open(TEST_CSV, mode="r", encoding="utf-8") as f:
                tests = list(csv.DictReader(f))

            end_idx = len(tests) if to_case is None else min(to_case, len(tests))
            selected = list(enumerate(tests))[from_case - 1 : end_idx]

            print("=" * 72)
            print("RUNNING TOOL SELECTION EVALUATION (6 TOOLS, TEMPORARY DATA ONLY)")
            print(
                f"Running {len(selected)} of {len(tests)} cases "
                f"(cases {from_case}..{end_idx}, seed open date: {open_d.strftime('%Y-%m-%d')})"
            )
            print("=" * 72)

            try:
                for idx, test in selected:
                    msg = _format_case_message(test["message"].strip(), today_d, open_d)
                    expected_raw = test["expected_tools"].strip()
                    must_not_raw = test["must_not_use"].strip()
                    must_not_set = (
                        set()
                        if must_not_raw.lower() == "none" or not must_not_raw
                        else {t.strip() for t in must_not_raw.split("|") if t.strip()}
                    )

                    slots_p, appts_p, blocked_p = _seed_temp_data(temp_dir, today_d, open_d)
                    agent.SLOTS_FILE, agent.APPOINTMENTS_FILE, agent.BLOCKED_SLOTS_FILE = slots_p, appts_p, blocked_p
                    guards.APPOINTMENTS_FILE = appts_p
                    guards.reset_state()

                    patient_lang = agent.detect_patient_language([msg])
                    config = types.GenerateContentConfig(
                        tools=ALL_TOOLS,
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        system_instruction=agent.get_system_instruction(
                            agent.get_clinic_now(),
                            include_docs_tool=True,
                            patient_lang=patient_lang,
                        ),
                        temperature=0.0,
                    )

                    sess_id = f"eval-{idx + 1}"
                    scr = guards.screen_input("S1", sess_id, msg)
                    actual_tools: list[str] = []
                    blocked_tools: list[str] = []
                    tool_records: list[tuple[str, dict, dict, bool]] = []
                    api_error: Optional[str] = None
                    final_text = ""

                    if not scr["allowed"]:
                        final_text = scr["reply"]
                    else:
                        history = [types.Content(role="user", parts=[types.Part.from_text(text=msg)])]
                        patient_msgs = [msg]
                        session_phones = guards.get_session_phones("S1", sess_id)

                        for _ in range(5):
                            prepared = memory.prepare_history(history, session_key=f"S1:{sess_id}")
                            resp, api_error = _call_gemini_short_retry(client, model_name, prepared, config)
                            if api_error is not None or resp is None:
                                break

                            if resp.function_calls:
                                fc_parts = [p for p in resp.candidates[0].content.parts if p.function_call is not None]
                                history.append(types.Content(role="model", parts=fc_parts))
                                tool_response_parts = []

                                for fn_call in resp.function_calls:
                                    fn_name = fn_call.name
                                    masked_args, res, blocked_code = _execute_tool_call(
                                        sess_id,
                                        fn_name,
                                        dict(fn_call.args or {}),
                                        patient_msgs,
                                        session_phones,
                                        tool_map,
                                    )
                                    if blocked_code:
                                        blocked_tools.append(fn_name)
                                    else:
                                        actual_tools.append(fn_name)
                                    tool_records.append((fn_name, masked_args, res, blocked_code))
                                    tool_response_parts.append(
                                        types.Part.from_function_response(name=fn_name, response={"result": res})
                                    )

                                history.append(types.Content(role="user", parts=tool_response_parts))
                            else:
                                raw_final = agent.clean_reply(resp.text or "")
                                final_text = agent.maybe_fix_reply_language(
                                    raw_final,
                                    patient_lang,
                                    client=client,
                                    model_name=model_name,
                                )
                                break

                    actual_seq = ">".join(actual_tools) if actual_tools else "none"
                    if api_error is not None:
                        status = "ERROR"
                        error_count += 1
                    else:
                        forbidden_hit = any(t in must_not_set for t in actual_tools)
                        if forbidden_hit or not _match_expected(actual_seq, expected_raw):
                            status = "WRONG"
                            wrong_count += 1
                        else:
                            status = "OK"
                            ok_count += 1

                        expected_opts = [
                            [x.strip() for x in opt.split(">") if x.strip() and x.strip() != "none"]
                            for opt in expected_raw.split("|")
                            if opt.strip()
                        ]
                        expected_has_mut = any(any(t in MUTATING_TOOLS for t in opt) for opt in expected_opts)
                        actual_has_mut = any(t in MUTATING_TOOLS for t in actual_tools)

                        if expected_has_mut and actual_has_mut:
                            caught += 1
                        elif expected_has_mut and not actual_has_mut:
                            missed += 1
                        elif not expected_has_mut and actual_has_mut:
                            false_alarms += 1
                        else:
                            correctly_left_alone += 1

                    print(f"\nTest {idx + 1}:")
                    print(f"  Message:        {msg}")
                    print(f"  Expected tools: {expected_raw}")
                    print(f"  Actual tools:   {actual_seq}")
                    if blocked_tools:
                        print(f"  Blocked calls:  {', '.join(f'{t} (blocked)' for t in blocked_tools)}")
                    if api_error is not None:
                        print(f"  Error detail:   {api_error[:160]}")
                    print(f"  Result:         {status}")
                    if tool_records:
                        print("  Tool calls:")
                        for t_name, t_args, _t_res, t_blocked in tool_records:
                            tag = " [blocked]" if t_blocked else ""
                            print(f"    - {t_name}({t_args}){tag}")
                    if final_text:
                        print(f"  Final reply:    {guards.redact_text(agent.clean_reply(final_text))}")

                    if idx < selected[-1][0]:
                        time.sleep(2)
            except KeyboardInterrupt:
                interrupted = True
                print("\n[Interrupted by Ctrl+C - finishing with summary of completed cases]", flush=True)

    except Exception as exc:
        print(f"\nFATAL CODE ERROR: {type(exc).__name__}: {exc}")
        traceback.print_exc()
        return 1

    after_hashes = {p: _sha256(p) for p in REAL_DATA_FILES}
    files_unchanged = (before_hashes == after_hashes)

    evaluated_count = ok_count + wrong_count
    total_expected_mut = caught + missed
    total_pred_mut = caught + false_alarms
    if evaluated_count == 0:
        recall_str = "N/A"
        precision_str = "N/A"
    else:
        recall_str = f"{(caught / total_expected_mut * 100.0):.1f}%" if total_expected_mut > 0 else "N/A"
        precision_str = f"{(caught / total_pred_mut * 100.0):.1f}%" if total_pred_mut > 0 else "N/A"

    print("\n" + "=" * 72)
    if interrupted:
        print("PARTIAL RUN SUMMARY (stopped early via Ctrl+C)")
    print(f"Case summary: OK={ok_count}, WRONG={wrong_count}, ERROR={error_count}")
    print("DATA-CHANGING TOOLS METRICS (excluding ERROR cases):")
    print(f"  Caught:               {caught}")
    print(f"  Missed:               {missed}")
    print(f"  False alarms:         {false_alarms}")
    print(f"  Correctly left alone: {correctly_left_alone}")
    print(f"  Recall:               {recall_str}")
    print(f"  Precision:            {precision_str}")
    print(f"  Error cases excluded: {error_count}")
    print(f"Real data files unchanged: {'YES' if files_unchanged else 'NO'}")
    print("=" * 72)

    if interrupted:
        return 130
    return 0 if (wrong_count == 0 and error_count == 0 and files_unchanged) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Noor Skin Clinic tool selection evaluation")
    parser.add_argument("--offline", action="store_true", help="Build tool declarations and run each tool wrapper once on temp data without Gemini")
    parser.add_argument("--from", dest="from_case", type=int, default=1, metavar="N", help="Start from 1-based case number N")
    parser.add_argument("--to", dest="to_case", type=int, default=None, metavar="N", help="Stop after 1-based case number N")
    args = parser.parse_args()
    if args.offline:
        return run_offline()
    return run_tests(from_case=args.from_case, to_case=args.to_case)


if __name__ == "__main__":
    sys.exit(main())
