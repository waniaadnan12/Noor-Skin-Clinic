"""Durable pending confirmations and deduplicated event log (sqlite3 stdlib only, no stdout)."""

from contextlib import closing
import json
import os
import secrets
import sqlite3
import threading
import time
from typing import Any, Optional

PENDING_TTL_SECONDS = 15 * 60       # waiting confirmations expire after 15 minutes
EVENT_TTL_SECONDS = 7 * 24 * 3600   # Slack processed event ID retention

_DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "durable.db")
_db_lock = threading.Lock()

_VALID_FINAL_STATUSES = ("done", "failed", "cancelled", "expired", "uncertain")


def get_db_path() -> str:
    """Return durable SQLite path, respecting CLINIC_DURABLE_DB env var for tests."""
    override = os.environ.get("CLINIC_DURABLE_DB", "").strip()
    return override if override else _DEFAULT_DB_PATH


def _connect() -> sqlite3.Connection:
    db_path = get_db_path()
    parent = os.path.dirname(os.path.abspath(db_path))
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_actions (
            action_id TEXT PRIMARY KEY,
            surface TEXT NOT NULL,
            owner_key TEXT NOT NULL,
            thread_key TEXT,
            user_key TEXT,
            tool_name TEXT NOT NULL,
            args_json TEXT,
            extra_json TEXT,
            status TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pending_surface_owner ON pending_actions (surface, owner_key, status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pending_thread ON pending_actions (surface, thread_key, status)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS processed_events (
            event_key TEXT PRIMARY KEY,
            created_at REAL NOT NULL
        )
        """
    )
    return conn


def _row_to_dict(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    if row is None:
        return None
    try:
        args = json.loads(row["args_json"]) if row["args_json"] else {}
    except Exception:
        args = {}
    try:
        extra = json.loads(row["extra_json"]) if row["extra_json"] else {}
    except Exception:
        extra = {}
    return {
        "action_id": row["action_id"],
        "surface": row["surface"],
        "owner_key": row["owner_key"],
        "thread_key": row["thread_key"] or "",
        "user_key": row["user_key"] or "",
        "tool_name": row["tool_name"],
        "args": args if isinstance(args, dict) else {},
        "extra": extra if isinstance(extra, dict) else {},
        "status": row["status"],
        "created_at": float(row["created_at"]),
        "updated_at": float(row["updated_at"]),
    }


def _expire_old_conn(conn: sqlite3.Connection, ts_now: float) -> int:
    cutoff = ts_now - PENDING_TTL_SECONDS
    cur = conn.execute(
        """
        UPDATE pending_actions
        SET status = 'expired', args_json = '', extra_json = '', updated_at = ?
        WHERE status = 'waiting' AND created_at < ?
        """,
        (ts_now, cutoff),
    )
    return int(cur.rowcount or 0)


def expire_old(now: Optional[float] = None) -> int:
    """Expire waiting rows older than 15 minutes and erase their args."""
    ts_now = time.time() if now is None else float(now)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                changed = _expire_old_conn(conn, ts_now)
                conn.execute("COMMIT")
                return changed
    except sqlite3.Error:
        return 0
    except Exception:
        return 0


def create_pending(
    surface: str,
    owner_key: str,
    tool_name: str,
    args: Optional[dict[str, Any]] = None,
    user_key: str = "",
    thread_key: str = "",
    extra: Optional[dict[str, Any]] = None,
    now: Optional[float] = None,
) -> str:
    """Save a new waiting confirmation row (cancelling older waiting rows for same owner)."""
    ts_now = time.time() if now is None else float(now)
    action_id = secrets.token_urlsafe(16)
    args_str = json.dumps(args or {}, ensure_ascii=False)
    extra_str = json.dumps(extra or {}, ensure_ascii=False)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                _expire_old_conn(conn, ts_now)
                conn.execute(
                    """
                    UPDATE pending_actions
                    SET status = 'cancelled', args_json = '', extra_json = '', updated_at = ?
                    WHERE surface = ? AND owner_key = ? AND status = 'waiting'
                    """,
                    (ts_now, str(surface), str(owner_key)),
                )
                conn.execute(
                    """
                    INSERT INTO pending_actions
                    (action_id, surface, owner_key, thread_key, user_key, tool_name, args_json, extra_json, status, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?)
                    """,
                    (
                        action_id,
                        str(surface),
                        str(owner_key),
                        str(thread_key or ""),
                        str(user_key or ""),
                        str(tool_name),
                        args_str,
                        extra_str,
                        ts_now,
                        ts_now,
                    ),
                )
                conn.execute("COMMIT")
        return action_id
    except sqlite3.Error:
        return action_id
    except Exception:
        return action_id


def get_action(action_id: str, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """Return a single pending action row by action_id after expiring stale waiting rows."""
    if not action_id:
        return None
    ts_now = time.time() if now is None else float(now)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                _expire_old_conn(conn, ts_now)
                conn.execute("COMMIT")
                row = conn.execute(
                    "SELECT * FROM pending_actions WHERE action_id = ?",
                    (str(action_id),),
                ).fetchone()
                return _row_to_dict(row)
    except sqlite3.Error:
        return None
    except Exception:
        return None


def get_latest_pending(
    surface: str,
    owner_key: str,
    now: Optional[float] = None,
    include_uncertain: bool = False,
) -> Optional[dict[str, Any]]:
    """Return the latest waiting or started (and optionally uncertain) action for (surface, owner_key)."""
    if not owner_key:
        return None
    ts_now = time.time() if now is None else float(now)
    statuses = "('waiting', 'started', 'uncertain')" if include_uncertain else "('waiting', 'started')"
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                _expire_old_conn(conn, ts_now)
                conn.execute("COMMIT")
                row = conn.execute(
                    f"""
                    SELECT * FROM pending_actions
                    WHERE surface = ? AND owner_key = ? AND status IN {statuses}
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT 1
                    """,
                    (str(surface), str(owner_key)),
                ).fetchone()
                return _row_to_dict(row)
    except sqlite3.Error:
        return None
    except Exception:
        return None


def has_active_thread(surface: str, thread_key: str, now: Optional[float] = None) -> bool:
    """Return True if thread_key has any waiting or started row on surface."""
    if not thread_key:
        return False
    ts_now = time.time() if now is None else float(now)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                _expire_old_conn(conn, ts_now)
                conn.execute("COMMIT")
                row = conn.execute(
                    """
                    SELECT 1 FROM pending_actions
                    WHERE surface = ? AND thread_key = ? AND status IN ('waiting', 'started')
                    LIMIT 1
                    """,
                    (str(surface), str(thread_key)),
                ).fetchone()
                return row is not None
    except sqlite3.Error:
        return False
    except Exception:
        return False


def claim_pending(
    action_id: str,
    owner_key: Optional[str] = None,
    now: Optional[float] = None,
) -> tuple[bool, Optional[dict[str, Any]]]:
    """Atomically claim a waiting action (waiting -> started). Only the winning caller gets True."""
    if not action_id:
        return False, None
    ts_now = time.time() if now is None else float(now)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                _expire_old_conn(conn, ts_now)
                if owner_key is not None:
                    cur = conn.execute(
                        """
                        UPDATE pending_actions
                        SET status = 'started', updated_at = ?
                        WHERE action_id = ? AND owner_key = ? AND status = 'waiting'
                        """,
                        (ts_now, str(action_id), str(owner_key)),
                    )
                else:
                    cur = conn.execute(
                        """
                        UPDATE pending_actions
                        SET status = 'started', updated_at = ?
                        WHERE action_id = ? AND status = 'waiting'
                        """,
                        (ts_now, str(action_id)),
                    )
                claimed = (cur.rowcount == 1)
                row = conn.execute(
                    "SELECT * FROM pending_actions WHERE action_id = ?",
                    (str(action_id),),
                ).fetchone()
                conn.execute("COMMIT")
                return claimed, _row_to_dict(row)
    except sqlite3.Error:
        return False, None
    except Exception:
        return False, None


def finish_pending(action_id: str, status: str, now: Optional[float] = None) -> bool:
    """Mark an action done/failed/cancelled/expired/uncertain and immediately erase its args."""
    if not action_id or status not in _VALID_FINAL_STATUSES:
        return False
    ts_now = time.time() if now is None else float(now)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    """
                    UPDATE pending_actions
                    SET status = ?, args_json = '', extra_json = '', updated_at = ?
                    WHERE action_id = ?
                    """,
                    (status, ts_now, str(action_id)),
                )
                conn.execute("COMMIT")
                return cur.rowcount > 0
    except sqlite3.Error:
        return False
    except Exception:
        return False


def mark_interrupted_as_uncertain(surface: Optional[str] = None, now: Optional[float] = None) -> int:
    """On server startup, transition stale in-flight 'started' rows to 'uncertain' without retrying."""
    ts_now = time.time() if now is None else float(now)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                if surface:
                    cur = conn.execute(
                        """
                        UPDATE pending_actions
                        SET status = 'uncertain', args_json = '', extra_json = '', updated_at = ?
                        WHERE surface = ? AND status = 'started'
                        """,
                        (ts_now, str(surface)),
                    )
                else:
                    cur = conn.execute(
                        """
                        UPDATE pending_actions
                        SET status = 'uncertain', args_json = '', extra_json = '', updated_at = ?
                        WHERE status = 'started'
                        """,
                        (ts_now,),
                    )
                conn.execute("COMMIT")
                return int(cur.rowcount or 0)
    except sqlite3.Error:
        return 0
    except Exception:
        return 0


def cancel_owner_waiting(surface: str, owner_key: str, now: Optional[float] = None) -> int:
    """Cancel waiting rows for (surface, owner_key) and erase their args (e.g. New chat)."""
    if not owner_key:
        return 0
    ts_now = time.time() if now is None else float(now)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    """
                    UPDATE pending_actions
                    SET status = 'cancelled', args_json = '', extra_json = '', updated_at = ?
                    WHERE surface = ? AND owner_key = ? AND status = 'waiting'
                    """,
                    (ts_now, str(surface), str(owner_key)),
                )
                conn.execute("COMMIT")
                return int(cur.rowcount or 0)
    except sqlite3.Error:
        return 0
    except Exception:
        return 0


def delete_user_pending(keys: Any) -> int:
    """Delete all pending rows matching any identifier in keys (used by forget me)."""
    targets = [str(k) for k in (keys or []) if k]
    if not targets:
        return 0
    placeholders = ",".join("?" for _ in targets)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    f"""
                    DELETE FROM pending_actions
                    WHERE owner_key IN ({placeholders})
                       OR user_key IN ({placeholders})
                       OR thread_key IN ({placeholders})
                    """,
                    targets * 3,
                )
                conn.execute("COMMIT")
                return int(cur.rowcount or 0)
    except sqlite3.Error:
        return 0
    except Exception:
        return 0


def mark_event_seen(event_keys: Any, now: Optional[float] = None) -> bool:
    """Atomically record Slack event keys; return False if any key was already processed."""
    if isinstance(event_keys, str):
        keys = [event_keys] if event_keys else []
    else:
        keys = list(dict.fromkeys(str(k) for k in (event_keys or []) if k))
    if not keys:
        return True
    ts_now = time.time() if now is None else float(now)
    cutoff = ts_now - EVENT_TTL_SECONDS
    placeholders = ",".join("?" for _ in keys)
    try:
        with _db_lock:
            with closing(_connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("DELETE FROM processed_events WHERE created_at < ?", (cutoff,))
                existing = conn.execute(
                    f"SELECT 1 FROM processed_events WHERE event_key IN ({placeholders}) LIMIT 1",
                    keys,
                ).fetchone()
                if existing is not None:
                    conn.execute("COMMIT")
                    return False
                conn.executemany(
                    "INSERT INTO processed_events (event_key, created_at) VALUES (?, ?)",
                    [(k, ts_now) for k in keys],
                )
                conn.execute("COMMIT")
                return True
    except sqlite3.Error:
        return True
    except Exception:
        return True
