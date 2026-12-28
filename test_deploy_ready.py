"""Offline deploy-readiness checks for Noor Skin Clinic (no network, no servers)."""

import ast
import fnmatch
import hashlib
import importlib
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATA_FILES = [
    "appointments.csv",
    "clinic_slots.csv",
    "blocked_slots.csv",
    "conversations.csv",
    "review_log.csv",
    "urgent_followups.csv",
]

REQUIRED_IGNORES = [
    ".env",
    ".streamlit/secrets.toml",
    "/appointments.csv",
    "conversations.csv",
    "blocked_slots.csv",
    "review_log.csv",
    "seen_sessions.csv",
    "urgent_followups.csv",
    "clinic_docs_staff/",
    "memory.db",
    "durable.db",
    "guard_log.csv",
    "guard_state.json",
    "guard_report.txt",
    "*.bak",
    "__pycache__/",
]


def _sha256_map() -> dict[str, str]:
    hashes = {}
    for name in DATA_FILES:
        path = os.path.join(BASE_DIR, name)
        if os.path.exists(path):
            with open(path, "rb") as f:
                hashes[name] = hashlib.sha256(f.read()).hexdigest()
        else:
            hashes[name] = "MISSING"
    return hashes


def _read_text(name: str) -> str:
    with open(os.path.join(BASE_DIR, name), "r", encoding="utf-8") as f:
        return f.read()


def _is_ignored(pattern_lines: list[str], target: str) -> bool:
    for raw in pattern_lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line == target:
            return True
        if fnmatch.fnmatch(target, line):
            return True
    return False


def main() -> int:
    before_hashes = _sha256_map()
    checks: list[tuple[str, bool, str]] = []

    # 1. .gitignore coverage
    gitignore_lines = _read_text(".gitignore").splitlines()
    missing_ignores = [item for item in REQUIRED_IGNORES if not _is_ignored(gitignore_lines, item)]
    checks.append((".gitignore required entries", len(missing_ignores) == 0, f"missing={missing_ignores}"))

    # 2. Dependency files present (and mcp included in requirements.txt for Streamlit Cloud)
    has_uv_lock = os.path.isfile(os.path.join(BASE_DIR, "uv.lock"))
    has_req = os.path.isfile(os.path.join(BASE_DIR, "requirements.txt"))
    req_src = _read_text("requirements.txt") if has_req else ""
    has_mcp_req = any(line.strip().lower().startswith("mcp") for line in req_src.splitlines())
    has_admin_page = os.path.isfile(os.path.join(BASE_DIR, "pages", "admin.py"))
    checks.append(("uv.lock, requirements.txt (with mcp), and pages/admin.py exist", has_uv_lock and has_req and has_mcp_req and has_admin_page, f"uv.lock={has_uv_lock}, req={has_req}, mcp={has_mcp_req}, admin={has_admin_page}"))

    # 3. app.py TZ="Asia/Karachi" + time.tzset() before load_dotenv() and stdio MCP wiring
    app_src = _read_text("app.py")
    ast.parse(app_src, filename="app.py")
    tz_idx = app_src.find('os.environ["TZ"] = "Asia/Karachi"')
    tzset_idx = app_src.find("time.tzset()")
    dotenv_idx = app_src.find("load_dotenv()")
    has_tz_try = ("try:" in app_src and "except Exception:" in app_src and tz_idx != -1 and tzset_idx != -1)
    tz_before_dotenv = (tz_idx != -1 and tzset_idx != -1 and dotenv_idx != -1 and tz_idx < tzset_idx < dotenv_idx)
    has_stdio_mcp = (
        "StdioServerParameters" in app_src
        and "stdio_client" in app_src
        and "clinic_server.py" in app_src
    )
    checks.append(("app.py Asia/Karachi TZ & tzset before load_dotenv + stdio MCP", has_tz_try and tz_before_dotenv and has_stdio_mcp, f"tz_try={has_tz_try}, before_dotenv={tz_before_dotenv}, stdio_mcp={has_stdio_mcp}"))

    # 4. clinic_server.py host/port env vars & TZ="Asia/Karachi"
    srv_src = _read_text("clinic_server.py")
    ast.parse(srv_src, filename="clinic_server.py")
    has_srv_host = 'os.getenv("CLINIC_HOST", "127.0.0.1")' in srv_src
    has_srv_port = ('os.getenv("CLINIC_PORT")' in srv_src and 'os.getenv("PORT")' in srv_src and '"8765"' in srv_src)
    srv_tz_ok = ('os.environ["TZ"] = "Asia/Karachi"' in srv_src and "time.tzset()" in srv_src)
    checks.append(("clinic_server.py host/port/TZ env vars & defaults", has_srv_host and has_srv_port and srv_tz_ok, f"host={has_srv_host}, port={has_srv_port}, tz={srv_tz_ok}"))

    # 5. slack_bot.py MCP_HTTP_URL & TZ="Asia/Karachi"
    sbot_src = _read_text("slack_bot.py")
    ast.parse(sbot_src, filename="slack_bot.py")
    has_sbot_env = 'os.getenv("MCP_HTTP_URL", "http://127.0.0.1:8765/mcp")' in sbot_src
    sbot_tz_ok = ('os.environ["TZ"] = "Asia/Karachi"' in sbot_src and "time.tzset()" in sbot_src)
    orig_url_env = os.environ.pop("MCP_HTTP_URL", None)
    try:
        import slack_bot
        importlib.reload(slack_bot)
        default_ok = slack_bot.MCP_HTTP_URL == "http://127.0.0.1:8765/mcp"
        os.environ["MCP_HTTP_URL"] = "https://example.invalid/mcp"
        importlib.reload(slack_bot)
        override_ok = slack_bot.MCP_HTTP_URL == "https://example.invalid/mcp"
    finally:
        if orig_url_env is None:
            os.environ.pop("MCP_HTTP_URL", None)
        else:
            os.environ["MCP_HTTP_URL"] = orig_url_env
        if "slack_bot" in sys.modules:
            importlib.reload(sys.modules["slack_bot"])
    checks.append(("slack_bot.py MCP_HTTP_URL/TZ env var & default", has_sbot_env and sbot_tz_ok and default_ok and override_ok, f"src={has_sbot_env}, tz={sbot_tz_ok}, default={default_ok}, override={override_ok}"))

    # 6. Real data files unchanged
    after_hashes = _sha256_map()
    data_unchanged = (before_hashes == after_hashes)
    checks.append(("Real data files SHA-256 unchanged", data_unchanged, "ok" if data_unchanged else "CHANGED"))

    all_ok = True
    for name, passed, info in checks:
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_ok = False
        print(f"[{status}] {name} ({info})")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
