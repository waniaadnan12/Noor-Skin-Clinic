"""End-to-end test for mcp_agent.py with byte-for-byte backup/restore of appointments.csv."""

import hashlib
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APPOINTMENTS_PATH = os.path.join(BASE_DIR, "appointments.csv")
MCP_AGENT_PATH = os.path.join(BASE_DIR, "mcp_agent.py")
TIMEOUT_SECONDS = 120


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_agent_with_inputs(lines: list[str]) -> str:
    """Run mcp_agent.py as a subprocess, feed lines to stdin, and return combined output."""
    stdin_text = "\n".join(lines) + "\n"
    proc = subprocess.Popen(
        [sys.executable, MCP_AGENT_PATH],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=BASE_DIR,
    )
    try:
        stdout, _ = proc.communicate(input=stdin_text, timeout=TIMEOUT_SECONDS)
        return stdout
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, _ = proc.communicate()
        raise TimeoutError(f"mcp_agent.py timed out after {TIMEOUT_SECONDS}s.\nPartial output:\n{stdout}")


def main() -> None:
    with open(APPOINTMENTS_PATH, "rb") as f:
        backup_bytes = f.read()
    backup_hash = sha256_bytes(backup_bytes)

    try:
        # Run 1: confirm with "yes"
        print("=" * 60)
        print("RUN 1: Booking with confirmation 'yes'")
        print("=" * 60)
        out1 = run_agent_with_inputs([
            "Hi, I want to book Dr. Sana Malik tomorrow at 11:00 AM, my name is Test Patient and phone is 03001234567",
            "yes",
            "bye",
        ])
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
        ])
        print(out2)

        with open(APPOINTMENTS_PATH, "rb") as f:
            after_run2_hash = sha256_bytes(f.read())
        print(f"appointments.csv unchanged after Run 2: {after_run2_hash == backup_hash}")

    finally:
        with open(APPOINTMENTS_PATH, "wb") as f:
            f.write(backup_bytes)
        with open(APPOINTMENTS_PATH, "rb") as f:
            restored_hash = sha256_bytes(f.read())
        print(f"\nFinal restore identical to backup: {restored_hash == backup_hash}")


if __name__ == "__main__":
    main()
