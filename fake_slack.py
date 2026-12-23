"""Local test harness sending fake Slack events directly to slack_bot.py."""

import csv
import hashlib
import os
import threading
import time
from typing import Optional

import slack_bot

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APPT_PATH = os.path.join(BASE_DIR, "appointments.csv")


def _sha256(data: Optional[bytes]) -> str:
    if data is None:
        return "ABSENT"
    return hashlib.sha256(data).hexdigest()


def _read_bytes(path: str) -> Optional[bytes]:
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return f.read()


def _restore_bytes(path: str, data: Optional[bytes]) -> None:
    if data is None:
        if os.path.exists(path):
            os.remove(path)
    else:
        with open(path, "wb") as f:
            f.write(data)


def _count_patient_rows(patient_name: str) -> int:
    if not os.path.exists(APPT_PATH):
        return 0
    with open(APPT_PATH, mode="r", encoding="utf-8") as f:
        return sum(1 for r in csv.DictReader(f) if (r.get("patient_name") or "").strip().lower() == patient_name.lower())


def _make_event(event_id: str, channel: str, ts: str, thread_ts: str, user: str, text: str) -> dict:
    return {
        "event_id": event_id,
        "event": {
            "type": "app_mention",
            "channel": channel,
            "ts": ts,
            "thread_ts": thread_ts,
            "user": user,
            "text": text,
        },
    }


def main() -> None:
    posted_lock = threading.Lock()
    posted: list[tuple[str, str]] = []

    def fake_say(text: str = "", thread_ts: str = "", **_kwargs):
        with posted_lock:
            posted.append((thread_ts, text))
        print(f"[BOT WOULD POST in thread={thread_ts}]:\n{text}\n")

    def wait_for_post(thread_ts: str, prev_count: int, timeout_s: float = 60.0) -> str:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            with posted_lock:
                thread_msgs = [t for ts, t in posted if ts == thread_ts]
                if len(thread_msgs) > prev_count:
                    return thread_msgs[-1]
            time.sleep(0.25)
        raise TimeoutError(f"Timed out waiting for bot reply in thread {thread_ts}")

    backup = _read_bytes(APPT_PATH)
    try:
        print("=== Scenario (a): Duplicate event ===")
        dup_ev = _make_event("EvDup1", "C1", "100.1", "100.1", "U1", "salam")
        slack_bot.handle_slack_event(dup_ev, fake_say)
        slack_bot.handle_slack_event(dup_ev, fake_say)
        wait_for_post("100.1", 0, timeout_s=60.0)
        print(f"After (a): Test Patient rows={_count_patient_rows('Test Patient')}, Test Two rows={_count_patient_rows('Test Two')}\n")

        print("=== Scenario (b): Thread A 3-message burst + 'yes' ===")
        slack_bot.handle_slack_event(_make_event("EvA1", "C1", "200.1", "200.1", "U_A", "salam"), fake_say)
        time.sleep(1.0)
        slack_bot.handle_slack_event(
            _make_event("EvA2", "C1", "200.2", "200.1", "U_A", "Dr. Sana Malik ke saath kal 11 baje, naam Test Patient, phone 03001234567"),
            fake_say,
        )
        time.sleep(1.0)
        slack_bot.handle_slack_event(_make_event("EvA3", "C1", "200.3", "200.1", "U_A", "booking kar dein"), fake_say)
        wait_for_post("200.1", 0, timeout_s=60.0)

        slack_bot.handle_slack_event(_make_event("EvA4", "C1", "200.4", "200.1", "U_A", "yes"), fake_say)
        reply_b = wait_for_post("200.1", 1, timeout_s=60.0)
        print(f"After (b): Test Patient rows={_count_patient_rows('Test Patient')} (expected 1), has_ref_id={'NSC-' in reply_b}\n")

        print("=== Scenario (c): Thread B booking + 'no' ===")
        slack_bot.handle_slack_event(
            _make_event("EvB1", "C1", "300.1", "300.1", "U_B", "Dr. Imran Siddiqui kal 10 baje book kar dein, naam Test Two, phone 03007654321"),
            fake_say,
        )
        wait_for_post("300.1", 0, timeout_s=60.0)

        slack_bot.handle_slack_event(_make_event("EvB2", "C1", "300.2", "300.1", "U_B", "no"), fake_say)
        wait_for_post("300.1", 1, timeout_s=60.0)
        print(f"After (c): Test Two rows={_count_patient_rows('Test Two')} (expected 0)\n")

        print("=== Thread memory separation ===")
        with slack_bot._state_lock:
            for k, hist in slack_bot._thread_histories.items():
                print(f"Thread {k}: {len(hist)} history turns")
    finally:
        _restore_bytes(APPT_PATH, backup)

    identical = _sha256(_read_bytes(APPT_PATH)) == _sha256(backup)
    print(f"\nappointments.csv identical to backup: {identical}")


if __name__ == "__main__":
    main()

