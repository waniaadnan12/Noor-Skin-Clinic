"""Test script for mcp_agent.py confirmation gate (run by user in terminal)."""

import csv
import hashlib
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APPTS_FILE = os.path.join(BASE_DIR, "appointments.csv")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_once(stdin_text: str, label: str) -> None:
    print("\n" + "=" * 60)
    print(f"RUN: {label}")
    print("=" * 60)
    proc = subprocess.Popen(
        [sys.executable, os.path.join(BASE_DIR, "mcp_agent.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        out, _ = proc.communicate(input=stdin_text, timeout=120)
        print(out)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
        print(f"TIMEOUT after 120s in {label}!")
        print(out)


def main() -> None:
    with open(APPTS_FILE, "rb") as f:
        backup_bytes = f.read()
    backup_hash = sha256_bytes(backup_bytes)

    try:
        # Run 1: confirm with "yes"
        run_once(
            "Hi, I want to book Dr. Sana Malik tomorrow at 11:00 AM, my name is Test Patient\nyes\nbye\n",
            "Run 1 (confirm = yes)",
        )
        print("--- New rows in appointments.csv for Test Patient ---")
        with open(APPTS_FILE, "r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row.get("patient_name", "").strip() == "Test Patient":
                    print(row)

        # Restore appointments.csv before Run 2
        with open(APPTS_FILE, "wb") as f:
            f.write(backup_bytes)

        # Run 2: decline with "no"
        run_once(
            "Hi, I want to book Dr. Sana Malik tomorrow at 11:00 AM, my name is Test Patient\nno\nbye\n",
            "Run 2 (confirm = no)",
        )
        with open(APPTS_FILE, "rb") as f:
            after_no_hash = sha256_bytes(f.read())
        print(f"appointments.csv unchanged after 'no': {after_no_hash == backup_hash}")

    finally:
        with open(APPTS_FILE, "wb") as f:
            f.write(backup_bytes)
        with open(APPTS_FILE, "rb") as f:
            final_hash = sha256_bytes(f.read())
        print(f"\nFinal restore identical to backup: {final_hash == backup_hash}")


if __name__ == "__main__":
    main()
