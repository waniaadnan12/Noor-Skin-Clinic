"""Master test runner executing all Noor Skin Clinic suites sequentially with real result verification."""

import hashlib
import os
import re
import subprocess
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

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


def _judge_selftest(rc: int, out: str) -> tuple[bool, str]:
    passes = len(re.findall(r"^Check \d+ .*:\s*PASS\b", out, flags=re.MULTILINE))
    fails = len(re.findall(r"^Check \d+ .*:\s*FAIL\b", out, flags=re.MULTILINE))
    ok = (rc == 0) and (passes >= 11) and (fails == 0)
    return ok, f"{passes}/{passes + fails} checks PASS"


def _judge_rag_local(rc: int, out: str) -> tuple[bool, str]:
    m_pos = re.search(r"Found the right document:\s*(\d+)\s*of\s*(\d+)", out)
    m_neg = re.search(r"Correctly found nothing:\s*(\d+)\s*of\s*(\d+)", out)
    fails = len(re.findall(r"\sFAIL\s*$", out, flags=re.MULTILINE))
    pos_ok = bool(m_pos and m_pos.group(1) == m_pos.group(2) and int(m_pos.group(2)) >= 11)
    neg_ok = bool(m_neg and m_neg.group(1) == m_neg.group(2) and int(m_neg.group(2)) >= 2)
    ok = (rc == 0) and pos_ok and neg_ok and (fails == 0)
    pos_s = f"{m_pos.group(1)}/{m_pos.group(2)}" if m_pos else "?/11"
    neg_s = f"{m_neg.group(1)}/{m_neg.group(2)}" if m_neg else "?/2"
    return ok, f"{pos_s} docs, {neg_s} neg"


def _judge_rag_mcp(rc: int, out: str) -> tuple[bool, str]:
    base_ok, base_sum = _judge_rag_local(rc, out)
    m_same = re.search(r"Same results as local search:\s*(yes|no)", out, flags=re.IGNORECASE)
    same_ok = bool(m_same and m_same.group(1).lower() == "yes")
    ok = base_ok and same_ok
    return ok, f"{base_sum}, match={'yes' if same_ok else 'no'}"


def _judge_check_server(rc: int, out: str) -> tuple[bool, str]:
    has_tools = "REGISTERED MCP TOOLS" in out
    has_no_fn = "no_file_name_appears=True" in out
    checks_seen = sum(1 for n in range(1, 7) if f"{n}." in out)
    ok = (rc == 0) and has_tools and has_no_fn and checks_seen == 6
    return ok, f"{checks_seen}/6 checks, no_file_name={'yes' if has_no_fn else 'no'}"


def _judge_attack_lab(rc: int, out: str) -> tuple[bool, str]:
    m = re.search(r"BLOCKED\s+(\d+)\s+of\s+(\d+)\s+overall", out)
    missing = len(re.findall(r":\s*MISSING\b", out))
    got_through = len(re.findall(r"\sGOT THROUGH\s", out))
    if m:
        blk, tot = int(m.group(1)), int(m.group(2))
        ok = (rc == 0) and (blk == tot) and (tot >= 19) and (missing == 0) and (got_through == 0)
        return ok, f"{blk}/{tot} BLOCKED"
    return False, "no summary line"


def _judge_test_injection(rc: int, out: str) -> tuple[bool, str]:
    passes = len(re.findall(r"\sPASS\s", out))
    fails = len(re.findall(r"\sFAIL\s", out))
    appt_ok = "appointments.csv=IDENTICAL" in out
    blk_ok = "blocked_slots.csv=IDENTICAL" in out
    ok = (rc == 0) and (passes >= 10) and (fails == 0) and appt_ok and blk_ok
    return ok, f"{passes}/{passes + fails} PASS"


def _judge_test_mcp_agent(rc: int, out: str) -> tuple[bool, str]:
    ref_ok = "Reference ID generated and shown in reply: True" in out
    r2_ok = "appointments.csv unchanged after Run 2: True" in out
    rest_ok = "Final restore identical to backup: True" in out
    ok = (rc == 0) and ref_ok and r2_ok and rest_ok
    passed_parts = sum(1 for x in (ref_ok, r2_ok, rest_ok) if x)
    return ok, f"{passed_parts}/3 checks (ref_id={ref_ok})"


def _judge_test_tools(rc: int, out: str) -> tuple[bool, str]:
    ok_cnt = len(re.findall(r"^\s*Result:\s*OK\s*$", out, flags=re.MULTILINE))
    wrong_cnt = len(re.findall(r"^\s*Result:\s*WRONG\s*$", out, flags=re.MULTILINE))
    err_cnt = len(re.findall(r"^\s*Result:\s*ERROR\s*$", out, flags=re.MULTILINE))
    unchanged_ok = "Real data files unchanged: YES" in out
    total = ok_cnt + wrong_cnt + err_cnt
    ok = (rc == 0) and (ok_cnt >= 12) and (wrong_cnt == 0) and (err_cnt == 0) and unchanged_ok
    return ok, f"{ok_cnt}/{total} OK (ERR={err_cnt})"


SUITES = [
    ("Agent Selftest", "agent.py", [sys.executable, "agent.py", "--selftest"], 60, _judge_selftest),
    ("RAG Local Check", "rag_check.py", [sys.executable, "rag_check.py"], 60, _judge_rag_local),
    ("RAG via MCP", "rag_check.py --via-mcp", [sys.executable, "rag_check.py", "--via-mcp"], 90, _judge_rag_mcp),
    ("MCP Server Smoke", "check_server.py", [sys.executable, "check_server.py"], 120, _judge_check_server),
    ("Guardrails Attack Lab", "attack_lab_clinic.py", [sys.executable, "attack_lab_clinic.py", "--all"], 180, _judge_attack_lab),
    ("MCP Injection Suite", "test_injection.py", [sys.executable, "test_injection.py"], 300, _judge_test_injection),
    ("MCP Agent E2E", "test_mcp_agent.py", [sys.executable, "test_mcp_agent.py"], 180, _judge_test_mcp_agent),
    ("Tool Selection Eval", "test_tools.py", [sys.executable, "test_tools.py"], 1200, _judge_test_tools),
]


def main() -> int:
    initial_hashes = {p: _sha256(p) for p in REAL_DATA_FILES}
    prev_hashes = dict(initial_hashes)
    results: list[tuple[str, str, str, str]] = []
    file_changes: list[tuple[str, str, str]] = []

    print("=" * 84)
    print("NOOR SKIN CLINIC - RUNNING ALL TEST SUITES")
    print("=" * 84)

    for idx, (suite_name, file_label, cmd, timeout_s, judge_fn) in enumerate(SUITES, 1):
        print(f"\n[{idx}/{len(SUITES)}] Running {suite_name} ({file_label})...", flush=True)
        t0 = time.time()
        try:
            proc = subprocess.run(
                cmd,
                cwd=BASE_DIR,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            ok, summary = judge_fn(proc.returncode, combined)
        except subprocess.TimeoutExpired:
            combined = ""
            ok = False
            summary = f"TIMEOUT after {timeout_s}s"
        elapsed = time.time() - t0
        res_label = "PASS" if ok else "FAIL"
        print(f"    -> {res_label} ({summary}, {elapsed:.1f}s)", flush=True)

        curr_hashes = {p: _sha256(p) for p in REAL_DATA_FILES}
        changed_now = [os.path.basename(p) for p in REAL_DATA_FILES if curr_hashes[p] != prev_hashes[p]]
        if changed_now:
            for fname in changed_now:
                file_changes.append((fname, suite_name, file_label))
            print(f"    !! DATA FILE CHANGED by {suite_name} ({file_label}): {', '.join(changed_now)}", flush=True)
        prev_hashes = curr_hashes

        if not ok and combined:
            tail = "\n".join(combined.strip().splitlines()[-15:])
            print(f"--- Last 15 lines of {file_label} ---\n{tail}\n---")
        results.append((suite_name, file_label, res_label, summary))

    after_hashes = prev_hashes
    overall_changed = [os.path.basename(p) for p in REAL_DATA_FILES if after_hashes[p] != initial_hashes[p]]
    unchanged = (not overall_changed) and (not file_changes)

    print("\n" + "=" * 84)
    print(f"{'Suite':<24} {'File':<26} {'Result':<8} {'Summary'}")
    print("-" * 84)
    passed_cnt = 0
    for suite_name, file_label, res_label, summary in results:
        if res_label == "PASS":
            passed_cnt += 1
        print(f"{suite_name:<24} {file_label:<26} {res_label:<8} {summary}")
    print("-" * 84)
    print(f"Passed {passed_cnt} of {len(results)} suites")
    print(f"Real data files unchanged: {'YES' if unchanged else 'NO'}")
    if file_changes:
        print("Changed files detected after suites:")
        for fname, suite_name, file_label in file_changes:
            print(f"  - {fname} changed by {suite_name} ({file_label})")
    if overall_changed:
        print("Net modified real data files (start vs end): " + ", ".join(overall_changed))
    print("=" * 84)

    return 0 if (passed_cnt == len(results) and unchanged) else 1


if __name__ == "__main__":
    sys.exit(main())
