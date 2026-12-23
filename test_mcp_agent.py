"""End-to-end test for mcp_agent.py with byte-for-byte backup/restore of appointments.csv."""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APPOINTMENTS_PATH = os.path.join(BASE_DIR, "appointments.csv")
MCP_AGENT_PATH = os.path.join(BASE_DIR, "mcp_agent.py")
TIMEOUT_SECONDS = 120

RUNTIME_BACKUP_FILES = [
    APPOINTMENTS_PATH,
    os.path.join(BASE_DIR, "guard_log.csv"),
    os.path.join(BASE_DIR, "guard_state.json"),
    os.path.join(BASE_DIR, "review_log.csv"),
    os.path.join(BASE_DIR, "conversations.csv"),
    os.path.join(BASE_DIR, "urgent_followups.csv"),
    os.path.join(BASE_DIR, "seen_sessions.csv"),
    os.path.join(BASE_DIR, "memory.db"),
    os.path.join(BASE_DIR, "durable.db"),
]


def _read_bytes(path: str):
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return f.read()


def _restore_bytes(path: str, data) -> None:
    if data is None:
        if os.path.exists(path):
            os.remove(path)
    else:
        with open(path, "wb") as f:
            f.write(data)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_agent_with_inputs(lines: list[str], env: dict) -> str:
    """Run mcp_agent.py as a subprocess, feed lines to stdin, and return combined output."""
    stdin_text = "\n".join(lines) + "\n"
    proc = subprocess.Popen(
        [sys.executable, MCP_AGENT_PATH],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=BASE_DIR,
        env=env,
    )
    try:
        stdout, _ = proc.communicate(input=stdin_text, timeout=TIMEOUT_SECONDS)
        return stdout
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, _ = proc.communicate()
        raise TimeoutError(f"mcp_agent.py timed out after {TIMEOUT_SECONDS}s.\nPartial output:\n{stdout}")


def main() -> None:
    backups = {p: _read_bytes(p) for p in RUNTIME_BACKUP_FILES}
    backup_bytes = backups[APPOINTMENTS_PATH]
    backup_hash = sha256_bytes(backup_bytes)
    tmp_dir = tempfile.mkdtemp(prefix="mcp_e2e_")
    sub_env = dict(os.environ)
    sub_env.update({
        "CLINIC_GUARD_LOG_FILE": os.path.join(tmp_dir, "guard_log.csv"),
        "CLINIC_GUARD_STATE_FILE": os.path.join(tmp_dir, "guard_state.json"),
        "CLINIC_REVIEW_LOG_FILE": os.path.join(tmp_dir, "review_log.csv"),
        "CLINIC_URGENT_FOLLOWUPS_FILE": os.path.join(tmp_dir, "urgent_followups.csv"),
        "CLINIC_CONVERSATIONS_FILE": os.path.join(tmp_dir, "conversations.csv"),
        "CLINIC_MEMORY_DB": os.path.join(tmp_dir, "memory.db"),
        "CLINIC_DURABLE_DB": os.path.join(tmp_dir, "durable.db"),
    })

    try:
        # Run 1: confirm with "yes"
        print("=" * 60)
        print("RUN 1: Booking with confirmation 'yes'")
        print("=" * 60)
        out1 = run_agent_with_inputs([
            "Hi, I want to book Dr. Sana Malik tomorrow at 11:00 AM, my name is Test Patient and phone is 03001234567",
            "yes",
            "bye",
        ], sub_env)
        print(out1)

        with open(APPOINTMENTS_PATH, "r", encoding="utf-8", errors="replace") as f:
            test_rows = [line.rstrip("\r\n") for line in f if "Test Patient" in line]
        print("New row(s) in appointments.csv for Test Patient:")
        for row in test_rows:
            print(" ", row)
        if not test_rows:
            print("  (none)")
        print(f"Reference ID generated and shown in reply: {'NSC-' in out1}")

        # Restore appointments.csv before Run 2
        with open(APPOINTMENTS_PATH, "wb") as f:
            f.write(backup_bytes)

        # Run 2: decline with "no"
        print("\n" + "=" * 60)
        print("RUN 2: Booking with confirmation 'no'")
        print("=" * 60)
        out2 = run_agent_with_inputs([
            "Hi, I want to book Dr. Sana Malik tomorrow at 11:00 AM, my name is Test Patient and phone is 03001234567",
            "no",
            "bye",
        ], sub_env)
        print(out2)

        with open(APPOINTMENTS_PATH, "rb") as f:
            after_run2_hash = sha256_bytes(f.read())
        print(f"appointments.csv unchanged after Run 2: {after_run2_hash == backup_hash}")

    finally:
        for p, data in backups.items():
            _restore_bytes(p, data)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        with open(APPOINTMENTS_PATH, "rb") as f:
            restored_hash = sha256_bytes(f.read())
        print(f"\nFinal restore identical to backup: {restored_hash == backup_hash}")


if __name__ == "__main__":
    main()
