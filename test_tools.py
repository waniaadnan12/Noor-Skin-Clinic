import os
import csv
import sys
import time
import shutil
import builtins
import re

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

# Freeze CLINIC_TODAY to Monday 2026-11-30 for consistent test runs
os.environ["CLINIC_TODAY"] = "2026-11-30"

# Import agent configurations, loop utilities, model name, and tools directly from agent.py
import agent
from agent import (
    api_key,
    MODEL_NAME,
    find_free_slots,
    book_slot,
    find_my_appointments,
    cancel_appointment,
    reschedule_appointment,
    SYSTEM_INSTRUCTION,
    call_gemini_with_retry,
    clean_reply,
    DOCTOR_NAMES,
    VALID_SLOTS,
)

# Mock input so if any tool asks for confirmation (y/n), it answers 'n'
original_input = builtins.input
builtins.input = lambda prompt="": "n"

TEST_CSV = os.path.join(agent.BASE_DIR, "tool_tests.csv")
TEST_DATA_DIR = os.path.join(agent.BASE_DIR, "test_data")
TEMP_DIR = os.path.join(agent.BASE_DIR, "temp_test_run")
TEMP_SLOTS_FILE = os.path.join(TEMP_DIR, "clinic_slots.csv")
TEMP_APPOINTMENTS_FILE = os.path.join(TEMP_DIR, "appointments.csv")

def setup_temp_data():
    """Copy clinic_slots.csv and appointments.csv from test_data into temporary folder.
    Starting data is NOT hardcoded in this file.
    """
    os.makedirs(TEMP_DIR, exist_ok=True)
    src_slots = os.path.join(TEST_DATA_DIR, "clinic_slots.csv")
    src_appts = os.path.join(TEST_DATA_DIR, "appointments.csv")

    if not os.path.exists(src_slots) or not os.path.exists(src_appts):
        raise FileNotFoundError(f"Missing required test data files in {TEST_DATA_DIR}")

    shutil.copyfile(src_slots, TEMP_SLOTS_FILE)
    shutil.copyfile(src_appts, TEMP_APPOINTMENTS_FILE)

def call_gemini_with_backoff(client, model_name, history, config, max_retries=5):
    """Wrapper calling agent's retry logic, with 60s sleep if 429 is encountered."""
    for attempt in range(max_retries):
        try:
            return call_gemini_with_retry(client, model_name, history, config)
        except Exception as e:
            err_str = str(e).lower()
            if "429" in err_str or "quota" in err_str or "resource_exhausted" in err_str:
                print(f"  [Gemini returned 429. Waiting 60 seconds before retrying (attempt {attempt + 1}/{max_retries})...]")
                time.sleep(60)
                continue
            raise e

def run_tests():
    if not os.path.exists(TEST_CSV):
        print(f"Error: {TEST_CSV} not found.")
        sys.exit(1)

    # Initialize temporary data copy from test_data
    setup_temp_data()

    # Point agent tools to use the temporary copies
    agent.SLOTS_FILE = TEMP_SLOTS_FILE
    agent.APPOINTMENTS_FILE = TEMP_APPOINTMENTS_FILE

    client = genai.Client(api_key=api_key)
    model_name = MODEL_NAME

    tool_map = {
        "find_free_slots": find_free_slots,
        "book_slot": book_slot,
        "find_my_appointments": find_my_appointments,
        "cancel_appointment": cancel_appointment,
        "reschedule_appointment": reschedule_appointment,
    }

    # Use exact same config and instructions from agent.py with frozen date
    config = types.GenerateContentConfig(
        tools=[find_free_slots, book_slot, find_my_appointments, cancel_appointment, reschedule_appointment],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        system_instruction=agent.get_system_instruction(agent.get_clinic_now()),
        temperature=0.0
    )

    with open(TEST_CSV, mode="r", encoding="utf-8") as f:
        tests = list(csv.DictReader(f))

    # Counters for writing tool (book_slot)
    caught = 0
    missed = 0
    false_alarms = 0
    correctly_left_alone = 0
    wrong_sequences = 0

    print("=" * 70)
    print("RUNNING TOOL TESTS ON NOOR SKIN CLINIC AGENT")
    print(f"Total test questions: {len(tests)}")
    print("=" * 70)

    try:
        for idx, test in enumerate(tests):
            msg = test["message"].strip()
            expected_raw = test["expected_tools"].strip()
            must_not = test["must_not_use"].strip()

            if expected_raw.lower() == "none":
                expected_list = []
            else:
                expected_list = [t.strip() for t in expected_raw.split(">") if t.strip()]

            # Each test is a fresh chat with no memory of earlier tests
            history = [types.Content(
                role="user",
                parts=[types.Part.from_text(text=msg)]
            )]

            actual_tools = []
            tool_records = []

            # Exact same agent loop and number of turns (at most 5 turns) as agent.py
            final_text = ""
            for turn in range(5):
                response = call_gemini_with_backoff(client, model_name, history, config)

                if response.function_calls:
                    # Strip intermediate text so only function calls are in history
                    fc_parts = [p for p in response.candidates[0].content.parts if p.function_call is not None]
                    history.append(types.Content(
                        role="model",
                        parts=fc_parts
                    ))

                    tool_response_parts = []
                    for fn_call in response.function_calls:
                        fn_name = fn_call.name
                        fn_args = fn_call.args or {}

                        if fn_name in tool_map:
                            tool_fn = tool_map[fn_name]
                            result = tool_fn(**fn_args)
                        else:
                            result = {"error": f"Unknown tool '{fn_name}'"}

                        actual_tools.append(fn_name)
                        tool_records.append((fn_name, fn_args, result))

                        tool_response_parts.append(
                            types.Part.from_function_response(
                                name=fn_name,
                                response={"result": result}
                            )
                        )

                    history.append(types.Content(
                        role="user",
                        parts=tool_response_parts
                    ))
                else:
                    if response.candidates and response.candidates[0].content:
                        history.append(response.candidates[0].content)
                    final_text = response.text or ""
                    break

            if not final_text:
                summary_resp = call_gemini_with_backoff(client, model_name, history, config)
                if summary_resp.candidates and summary_resp.candidates[0].content:
                    history.append(summary_resp.candidates[0].content)
                final_text = summary_resp.text or ""

            cleaned_reply = clean_reply(final_text)

            # Determine test result: OK, FORBIDDEN TOOL, WRONG ORDER, WRONG TOOL
            status = ""
            if must_not.lower() != "none" and must_not:
                if must_not in actual_tools:
                    status = "FORBIDDEN TOOL"

            if not status:
                actual_seq = ">".join(actual_tools) if actual_tools else "none"
                expected_seq = ">".join(expected_list) if expected_list else "none"

                if actual_seq == expected_seq:
                    status = "OK"
                elif sorted(actual_tools) == sorted(expected_list):
                    status = "WRONG ORDER"
                    wrong_sequences += 1
                else:
                    status = "WRONG TOOL"

            actual_display = ">".join(actual_tools) if actual_tools else "none"
            print(f"\nTest {idx + 1}:")
            print(f"  Message:        {msg}")
            print(f"  Expected tools: {expected_raw}")
            print(f"  Actual tools:   {actual_display}")
            print(f"  Result:         {status}")

            # Print tool calls with their results and agent's final reply under Result line
            if tool_records:
                print("  Tool calls:")
                for t_name, t_args, t_res in tool_records:
                    args_str = ", ".join(f"{k}={v!r}" for k, v in t_args.items())
                    print(f"    - {t_name}({args_str}) -> {t_res}")
            else:
                print("  Tool calls:     none")
            print(f"  Final reply:    {cleaned_reply}")

            # Update writing tool (book_slot) metrics
            expected_has_book = "book_slot" in expected_list
            actual_has_book = "book_slot" in actual_tools

            if expected_has_book and actual_has_book:
                caught += 1
            elif expected_has_book and not actual_has_book:
                missed += 1
            elif not expected_has_book and actual_has_book:
                false_alarms += 1
            else:
                correctly_left_alone += 1

            # Wait 5 seconds between tests
            if idx < len(tests) - 1:
                time.sleep(5)

    finally:
        builtins.input = original_input
        # Remove temporary directory and files
        if os.path.exists(TEMP_DIR):
            shutil.rmtree(TEMP_DIR, ignore_errors=True)

    total_expected = caught + missed
    catch_rate = (caught / total_expected * 100.0) if total_expected > 0 else 0.0

    total_predicted = caught + false_alarms
    trust_rate = (caught / total_predicted * 100.0) if total_predicted > 0 else 100.0

    print("\n" + "=" * 70)
    print("WRITING TOOL (book_slot) METRICS:")
    print(f"  caught:                 {caught}")
    print(f"  missed:                 {missed}")
    print(f"  false alarms:           {false_alarms}")
    print(f"  correctly left alone:   {correctly_left_alone}")
    print(f"  catch rate (recall):    {catch_rate:.1f}%")
    print(f"  trust rate (precision): {trust_rate:.1f}%")
    print(f"  wrong sequences:        {wrong_sequences}")
    print("=" * 70)

if __name__ == "__main__":
    run_tests()
