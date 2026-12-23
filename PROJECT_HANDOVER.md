# Noor Skin Clinic AI Agent — Comprehensive Project Handover Document

**Prepared:** 2026-12-23  
**Repository / Workspace Root:** `Noor_Skin_Clinic/` (`agent.py` base directory)  
**Target Audience:** Incoming AI assistant continuing development seamlessly from the current codebase and git state (`HEAD` `72935f6 Add phone and reference ID (not tested yet)`, with only `PROJECT_HANDOVER.md` untracked in `git status -s`).

---

## 1. Project Overview

### What This Project Is
Noor Skin Clinic AI Agent is a multi-surface, security-hardened conversational appointment assistant and staff operations platform for **Noor Skin Clinic** (a dermatology clinic in Karachi, Pakistan operating in the `Asia/Karachi` timezone).

### Problems It Solves
1. **24/7 Bilingual Patient Reception:** Answers clinic policy questions and handles appointment discovery, booking, rescheduling, and cancellation in **English** and **Roman Urdu** (including local time expressions such as *saade 10 baje*, *kal*, *parson*, and Urdu weekday names like *peer*, *mangal*, *budh*, *jumeraat*, *juma*, *itwar*).
2. **Multi-Channel Access with Consistent Guardrails:** Exposes clinic workflows across five surfaces—CLI terminal (`S1`), Streamlit web app (`S2`), MCP terminal agent (`S3`), MCP stdio/HTTP server (`S4`), and Slack bot (`S5`)—all governed by a shared Python validation, guardrail, RAG, and memory layer.
3. **Safety, Privacy & Prompt-Injection Defense:** Prevents medical advice hallucinations, routes urgent medical symptoms immediately to emergency care + optional callback capture without invoking an LLM, enforces code-level confirmation before mutating bookings, verifies patient lookups via **phone number + generated reference ID (`NSC-XXXX`)**, redacts PII/secrets, and prevents cross-user or indirect prompt-injection leaks.
4. **Staff Visibility & Schedule Control:** Provides clinic staff with a passcode-protected Admin Console (`pages/admin.py`) to inspect logged conversations, review urgent follow-ups and booking changes, view appointments (including phone and reference ID), and block doctor slots/days.

### Overall Objective
Provide a production-structured educational/prototype clinic assistant where **business rules, identity verification, confirmations, PII redaction, RAG grounding, and memory writes are enforced deterministically in Python code**, rather than relying solely on LLM system prompts.

### Intended Users
- **Patients:** Book, check, reschedule, or cancel 20-minute dermatology appointments; ask clinic FAQs; report urgent symptoms for callback.
- **Clinic Front Desk / Staff / Admin:** Monitor chats, respond to urgent follow-ups, cancel appointments, and block doctor schedules via the Admin Console (`pages/admin.py`) or `desk`/`staff` MCP doors (`clinic_server.py`).
- **External MCP Clients:** Desktop/IDE agents (Claude Code, Antigravity, Gemini CLI) connecting over stdio (`desk` or `staff` role) or authenticated HTTP (`customer` role).

---

## 2. AI Agents & Surfaces Overview

The project intentionally organizes **five interactive/tool surfaces (`S1`–`S5`)** around one shared business-logic core (`agent.py`), one shared guard module (`guards.py`), one local RAG module (`clinic_rag.py`), and one memory module (`memory.py`). In addition, a passcode-gated **Admin Console** (`pages/admin.py`) serves clinic staff.

| Surface ID | File / Entry Point | Role & Purpose | LLM Used? | Tools Exposed / Allowed | Memory Scope |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **S1** | `agent.py` | Direct terminal CLI chat agent + shared core tools module (`book_slot`, `find_free_slots`, etc.) | Yes (`GEMINI_MODEL`, default `gemini-3.1-flash-lite`) | `find_free_slots`, `book_slot`, `find_my_appointments`, `cancel_appointment`, `reschedule_appointment`, `search_clinic_docs` | Short-term in-memory only (`memory.prepare_history`) |
| **S2** | `app.py` | Primary patient-facing Streamlit web UI with Confirm slips, doctor cards, quick-reply chips, and sidebar navigation | Yes (`MODEL_NAME`) | Read-only in loop (`find_free_slots`, `find_my_appointments`, `search_clinic_docs`); mutating (`book_slot`, `cancel_appointment`, `reschedule_appointment`) intercepted for UI Confirm buttons | Short-term in-memory (`st.session_state.gemini_history` + `memory.prepare_history`), plus redacted `conversations.csv` admin log |
| **S3** | `mcp_agent.py` | Terminal chat agent that gets tool schemas dynamically from `clinic_server.py` over MCP `stdio` | Yes (`MODEL_NAME`) | Dynamic from MCP `desk` server (6 tools: `find_free_slots`, `book_slot`, `find_my_appointments`, `cancel_appointment`, `reschedule_appointment`, `search_clinic_docs`) | Short-term in-memory (`contents` + `memory.prepare_history`) |
| **S4** | `clinic_server.py` | Stateless MCP server (`MCPServer("Noor Skin Clinic")`) with 3 role doors (`customer` HTTP, `desk` stdio, `staff` stdio + key) | No | `customer` (HTTP): `find_free_slots`, `book_slot`, `search_clinic_docs` (3 exact). `desk` (stdio): 6 tools. `staff` (stdio + key): 6 tools + `block_slot` (7 tools) | **Stateless** (no chat/profile memory) |
| **S5** | `slack_bot.py` | Slack Socket Mode bot (`App` + `SocketModeHandler`) talking to `clinic_server.py --http` via `CLINIC_SERVER_TOKEN` | Yes (`agent.MODEL_NAME`) | Dynamic from HTTP MCP server (`find_free_slots`, `book_slot`, `search_clinic_docs`); cancel/reschedule direct patients to call clinic | Short-term (`chat_memory` in `memory.db`, per channel+thread) **AND** Long-term verified profile (`profiles` in `memory.db`, keyed `"slack:<user_id>"`) |
| **Admin** | `pages/admin.py` | Passcode-gated Streamlit Admin Console (4 tabs: Conversations, Review queue, Appointments, Schedule control) | No | Direct CSV read/write + `guards.load_urgent_followups` / `guards.mark_contacted` + `agent` helpers | Reads `conversations.csv`, `review_log.csv`, `urgent_followups.csv`, `appointments.csv`, `blocked_slots.csv`, `seen_sessions.csv` |

### How Agents and Modules Communicate and Work Together

1. **Core Flow (`S1`, `S2`, `S3`, `S5`):**
   - Incoming patient message -> `guards.screen_input(surface, user_id, text, ctx)` (normalizes Unicode, resets per-message search counter, enforces `rate_limit`, handles deterministic `"forget me"` / `"what do you remember"` commands, manages multi-turn `urgent_contact` capture, intercepts `urgent_route` symptoms, runs `injection_filter` and `scope_filter`, increments `daily_cap`, and records typed phones in RAM via `record_session_phone`).
   - History passed through `memory.prepare_history(...)` (caps to 12 messages / 4000 chars, replaces urgent messages with placeholders, redacts *earlier* turns while preserving the active user turn unredacted so typed phone extraction works, and never splits function-call/response pairs).
   - Gemini returns text or `function_calls` (`automatic_function_calling` disabled).
   - Before execution, code enforces typed identity checks (`agent.patient_typed_name`, `agent.resolve_session_phone`, `agent.sanitize_ref_id`), obtains explicit confirmation (`yes`/`no` prompt in `S1`/`S3`/`S5`, or Confirm button slip in `S2`), and checks `guards.check_tool_call(...)` (`tool_allowlist`, `search_limit`, `confirm_in_code`, `identity_lock`, `lockout`).
   - Executed tool result passes through `guards.screen_tool_result(...)` (strips raw `phone` key, fences `patient_name` and RAG pieces, redacts PII).
   - Final LLM reply runs through `agent.guard_unconfirmed_mutation_reply(...)` (prevents hallucinated booking/cancel/reschedule claims if no mutating tool actually returned `success=True`) and `guards.screen_output(...)` (`redact`, `other_patients`, `safe_output`, `MAX_REPLY_CHARS=1200`).
2. **MCP Flow (`S3 -> S4`, `S5 -> S4`, external clients -> `S4`):**
   - `mcp_agent.py` spawns `clinic_server.py` over `stdio` (`desk` role), converts `list_tools()` schemas to `types.FunctionDeclaration`, checks `is_read_only_tool()` (`read_only_hint == True`), prompts stdin confirmation for non-read-only tools, and calls `session.call_tool(...)`.
   - `slack_bot.py` connects to `clinic_server.py --http` at `http://127.0.0.1:8765/mcp` with `Authorization: Bearer <CLINIC_SERVER_TOKEN>` (using an adapter `streamablehttp_client` wrapping `mcp 2.x`'s `streamable_http_client`), buffers rapid thread messages for `3.0` seconds (`BURST_WAIT_SECONDS`), checks `_seen_event_ids` for deduplication, stores `_pending_confirmations[thread_key]` for `book_slot`, and updates SQLite verified profiles via `memory.update_profile_from_event(...)`.
   - `clinic_server.py` wraps tool handlers in `_guard_server_call` (write rate-limit + `name:`/`ref:`/`phone:` lockout) and `_guard_server_result` (lockout recording + `fence` + recursive `redact`), while `search_clinic_docs` enforces query length/non-empty validation and an in-process 20 searches/minute sliding rate limit (`_search_rate_lock`).

---

## 3. Work Completed So Far

Based on repository files and git history (`65ce45a` through `72935f6` + current uncommitted updates):

1. **Core Scheduling Engine (`agent.py`):**
   - 4 dermatologists (`DOCTOR_NAMES`: `Dr. Ayesha Khan`, `Dr. Imran Siddiqui`, `Dr. Sana Malik`, `Dr. Farah Naeem`), 21 daily 20-minute slots (`VALID_SLOTS`, 10:00 AM–4:40 PM, Mon–Sat, closed Sundays), 15-day booking window (`MAX_DAYS_AHEAD = 15`), Asia/Karachi clock with `CLINIC_TODAY` test override.
   - Roman Urdu + English date/time parser (`resolve_date`, `resolve_date_input`, `normalize_time`, handling *kal*, *parson*, *aaj*, *saade X baje*, *X baje*, and year rollover).
   - Smart alternative suggestions (`nearest_free_slots`, `get_nearest_open_dates_for_doctor`, `load_blocked_slots`).
   - Built-in `--selftest` (`run_selftest()`, currently 10 checks covering booking/cancel/reschedule, busy-slot safety, 15-day window, blocked slots, year rollover, `phone + ref_id` verification, and unique `NSC-XXXX` generation).

2. **Streamlit Patient App & Admin Console (`app.py`, `clinic_theme.py`, `pages/admin.py`):**
   - Deep-green & cream custom CSS (`clinic_theme.py`, `CUSTOM_CSS`) with doctor cards showing live "Free today" counts (respecting `now_mins > 0` midnight logic and `blocked_slots.csv`), quick-reply chips, example prompt buttons, "New chat" session reset, and "What the agent did" expanders.
   - Interactive confirmation slips (`st.session_state.pending_action` -> **Confirm booking** / **Confirm cancellation** / **Confirm new time** buttons) + post-action styled confirmation slips (`st.session_state.confirmed_slip`) displaying `Reference ID` and masked `Phone` (`****1234`). Typing "yes" in chat cannot trigger mutations directly because mutating tools are excluded from `tool_map` during chat turns and require button clicks.
   - Localized Roman Urdu/English status & confirmation messages (`detect_patient_language`, `build_action_status_reply`).
   - Admin Console (`pages/admin.py`) gated by `hmac.compare_digest` against `ADMIN_PASSCODE`, featuring 6 live metric cards, urgent patient banner, Conversations viewer, Review queue (urgent/cancellation/reschedule + **Mark contacted** masking urgent phones to last 4 digits), Appointments table (now showing `Ref ID`, `Patient`, `Phone`, `Doctor`, `Date`, `Time`, `Status`, CSV download, cancel cards, search by name/ref ID/phone), and Schedule control (block slot or whole day `ALL` + overlap warning).

3. **MCP Server, Client & CLI MCP Agent (`clinic_server.py`, `clinic_client.py`, `mcp_agent.py`, `.mcp.json`):**
   - Role-based registration (`build_server("customer" | "desk" | "staff")`), stdio and uvicorn streamable HTTP transport on `127.0.0.1:8765/mcp`.
   - `_BearerAuthMiddleware` with `hmac.compare_digest` against `CLINIC_SERVER_TOKEN` (HTTP `401` on missing/wrong token).
   - `staff` role verification requiring `CLINIC_STAFF_KEY` env var matching `.env` `CLINIC_ADMIN_KEY` (exits code 1 on mismatch/missing).
   - Updated `mcp_agent.py` with `call_s3_turn`, dynamic tool schema conversion, read-only check, and terminal confirmation.

4. **Slack Bot (`slack_bot.py`, `fake_slack.py`):**
   - Socket Mode listener handling `app_mention` and `message` events (DM + active threads without `@mention`).
   - Event deduplication (`_seen_event_ids`), 3-second burst coalescing (`_pending_bursts`), code-enforced `yes`/`haan`/`ji` booking confirmation (`_pending_confirmations`), Markdown-to-Slack `*bold*` conversion (`_to_slack_mrkdwn`), and local test harness (`fake_slack.py`).

5. **Guardrails & Security Layer (`guards.py`, `attack_lab_clinic.py`):**
   - 20 runtime-toggleable guard flags in `CONFIG` covering rate limiting (`5/60s`), daily LLM cap (`300/day` in `guard_state.json`), brute-force lockout (`3` fails -> `10m`), session patient-name lock (`identity_lock`), prompt injection & compact-token filter, out-of-scope filter, urgent symptom routing + 3-attempt contact capture (`urgent_followups.csv`), tool allowlist + confirmation-in-code, indirect injection fencing (`<patient_data>` and `fence_doc_text`), PII redaction preserving `CLINIC_PUBLIC_NUMBERS`, other-patient name masking, safe-output (code/XSS/filenames/links/API keys/env secrets/8-word prompt leak), per-message RAG budget (`SEARCH_LIMIT = 2`), and 4 memory guards.
   - 19-row automated security lab (`attack_lab_clinic.py` supporting `--all` and `--none` modes, temporary isolated data files, byte-for-byte backup/restore, AST/RAG/memory wiring checks, and RAG matrix output to `guard_report.txt`).

6. **Clinic Document RAG (`clinic_rag.py`, `clinic_docs/*.md`, `rag_check.py`):**
   - 6 markdown knowledge docs (`01_about_and_timings.md` through `06_faq_and_limits.md`) with `# Title`, `## ` headings, and `Also asked as:` bilingual synonyms.
   - Pure-Python keyword tokenizer & scorer (3x boost on headings/`Also asked as`, prefix matching, max 900 chars/chunk, top 3 hits, path-escape & `clinic_docs_staff` blocking, `CLINIC_DOCS_DIR` env override for isolated tests).
   - Wired across all 5 surfaces (`S1`–`S5`), including conditional RAG instructions in `mcp_agent.py` and `slack_bot.py`, plus `rag_check.py` (`local` and `--via-mcp`) passing 11/11 positive and 2/2 negative queries locally.

7. **Short-Term & Long-Term Memory (`memory.py`):**
   - SQLite `memory.db` with `profiles` (Slack `slack:`-verified only, 90-day TTL) and `chat_memory` (24-hour TTL, max 12 messages, max 4000 chars, max 500 chars/msg).
   - `prepare_history` keeps conversations bounded, redacts earlier user turns, replaces urgent-flow messages with `"[urgent message not stored]"`, and never splits tool-call/response turns.
   - Write-isolation & anti-poisoning: profiles only written by code on validated `"booked"` (validates doctor against `DOCTOR_NAMES`, patient name via `sanitize_patient_name` + no injection phrases, time converted to `"morning"`/`"afternoon"`) and `"language"` events.
   - Deterministic `"forget me"` (`FORGET_ME_PHRASES` -> deletes profile, chat memory, `conversations.csv` session/hashed rows, and calls `withdraw_urgent_contact`, preserving `appointments.csv`) and `"what do you remember about me"` (`describe_memory`) handled before `injection_filter` with 0 LLM calls.

8. **Booking & Lookup Verification Upgrade (Latest Work):**
   - Booking requires BOTH typed `patient_name` and typed `phone` across `S1`–`S5`.
   - `book_slot` generates a unique random `NSC-XXXX` reference ID in Python (`generate_ref_id`, unambiguous character set `23456789ABCDEFGHJKLMNPQRSTUVWXYZ`).
   - `find_my_appointments`, `cancel_appointment`, and `reschedule_appointment` now verify **phone + reference ID** (checked in code; identical non-revealing `NO_MATCH_APPT_MSG`; legacy rows without phone/`ref_id` hidden in chat; lockout triggered on `S<n>:<id>`, `ref:...`, and `phone:...`).
   - `appointments.csv` header upgraded safely to `patient_name,doctor,date,time,booked_at,status,phone,ref_id`; Admin Appointments tab displays `Ref ID` and `Phone`.

---

## 4. Current Development Status

| Area | Status | Evidence / Verification State |
| :--- | :--- | :--- |
| Syntax compilation across all active modules | **Completed & Verified** | `uv run python -m py_compile agent.py app.py guards.py memory.py clinic_server.py mcp_agent.py slack_bot.py pages/admin.py attack_lab_clinic.py check_server.py test_injection.py test_mcp_agent.py fake_slack.py` exited `0` after the latest code edits. |
| Core scheduling tools, privacy & `ref_id` logic (`agent.py --selftest`) | **Completed & Verified** | `uv run python agent.py --selftest` ran after the latest edits and passed **10 of 10** checks. |
| Local clinic-doc RAG (`clinic_rag.py`, `rag_check.py`) | **Completed & Verified** | `uv run python rag_check.py` ran after the latest edits and passed **11 of 11** positive + **2 of 2** negative checks. |
| Pre-latest features (Urgent follow-up, RAG wiring, Memory + Attack 18) | **Code Complete; Needs Live Re-verification** | Prior `guard_report.txt` on disk shows `BLOCKED 19 of 19 overall` before Attack 19 existed; `attack_lab_clinic.py`, `rag_check.py --via-mcp`, `check_server.py`, `test_injection.py`, `test_mcp_agent.py`, `fake_slack.py`, and Streamlit `app.py` **cannot run inside this sandbox** (sandbox hangs on subprocess pipes/HTTP/Streamlit). |
| Phone + `ref_id` updates across `app.py`, `pages/admin.py`, `guards.py`, `clinic_server.py`, `mcp_agent.py`, `slack_bot.py`, and tests | **Committed (`72935f6`); Pending User Local Run** | Committed under `72935f6 Add phone and reference ID (not tested yet)` (`git status -s` shows only `?? PROJECT_HANDOVER.md`). All `.py` modules compile cleanly; end-to-end live behavior across Streamlit, MCP server, Slack, and `attack_lab_clinic.py` awaits local execution outside the sandbox. |
| `README.md` documentation & `guard_report.txt` | **Partially Outdated (Stale)** | `README.md` still shows pre-phone/`ref_id` tool input tables/examples (lines 56–60, 142, 197, 293–333, 372) and still has `"Results: fill in after running ..."` placeholders. `guard_report.txt` is from an earlier 19-attack run (before Attack 19 was added) and lists `S2`/`S3`/`S5` RAG matrix cells as `WIRED` where live UI/pipe runs weren't executed. |
| Legacy Gemini tool-calling benchmark (`test_tools.py`, `tool_tests.csv`) | **Outdated / Predecessor Script** | `test_tools.py` imports `agent.py` directly (only tests 5 tools with an old mocked `input` returning `"n"` and does not seed `phone`/`ref_id` or `search_clinic_docs`). |

---

## 5. Technical Architecture

### Tech Stack & Dependencies (`pyproject.toml` / `requirements.txt`)
- **Python:** `>=3.14` (managed via `uv` + `uv.lock`; `.python-version`)
- **LLM SDK:** `google-genai>=3.6.1` (`gemini-3.1-flash-lite` default via `GEMINI_MODEL`)
- **Web UI:** `streamlit>=1.67.0` + `pandas`
- **MCP:** `mcp>=2` (`mcp.server.mcpserver`, `uvicorn` HTTP transport, `stdio` & `streamable_http` clients)
- **Slack:** `slack-bolt>=1.31.1` (Socket Mode)
- **Config:** `python-dotenv>=1.2.4`
- **Built-in stdlib used heavily:** `sqlite3`, `csv`, `re`, `hmac`, `hashlib`, `secrets`, `unicodedata`, `threading`, `asyncio`, `zoneinfo`, `ast`, `pathlib`, `tempfile`, `contextlib`, `html`, `argparse`, `json`

### Project Folder Structure
```text
Noor_Skin_Clinic/
├── .env                        # Local secrets (gitignored; never commit or read aloud)
├── .env.example                # Template of required env variables
├── .gitignore                  # Ignores secrets, runtime CSVs, backups, memory.db*, guard_report.txt, clinic_docs_staff/
├── .mcp.json                   # Claude Code stdio MCP config for "noor-skin-clinic"
├── .python-version             # Python version pin
├── .streamlit/                 # Streamlit local config/secrets (secrets.toml gitignored)
├── README.md                   # Project documentation (needs sync for phone + ref_id details)
├── pyproject.toml              # uv / PEP 621 project metadata & dependencies
├── requirements.txt            # Minimal pip dependency list
├── uv.lock                     # Locked dependency versions
│
├── agent.py                    # Core tools, business rules, S1 CLI loop, selftest (2,649 lines, ~120 KB)
├── app.py                      # S2 Streamlit patient chat + Confirm slips + sidebar navigation
├── pages/
│   └── admin.py                # Passcode-protected Admin Console (4 tabs)
├── clinic_theme.py             # Shared custom CSS & typography/slip styles (CUSTOM_CSS)
│
├── guards.py                   # Shared 4-hook guardrail module (CONFIG with 20 switches)
├── clinic_rag.py               # Local keyword RAG over clinic_docs/*.md
├── memory.py                   # SQLite short-term chat_memory + Slack-only profiles + forget_user
├── clinic_server.py            # S4 MCP server (customer HTTP, desk stdio, staff stdio+key)
├── clinic_client.py            # Minimal HTTP MCP verification client
├── mcp_agent.py                # S3 MCP stdio Gemini chat agent
├── slack_bot.py                # S5 Slack Socket Mode bot -> HTTP MCP server
│
├── clinic_docs/                # Committed public clinic markdown docs (6 .md files)
│   ├── 01_about_and_timings.md
│   ├── 02_fees_and_payment.md
│   ├── 03_booking_cancel_reschedule.md
│   ├── 04_first_visit_what_to_bring.md
│   ├── 05_location_and_contact.md
│   └── 06_faq_and_limits.md
├── clinic_docs_staff/          # Gitignored private folder (explicitly blocked by clinic_rag.py)
│
├── clinic_slots.csv            # Doctor timetable (4 doctors x 21 slots = 84 rows + header)
├── appointments.csv            # Live booking storage (header: patient_name,doctor,date,time,booked_at,status,phone,ref_id; gitignored)
├── appointments_sample.csv     # Committed sample starter CSV
├── blocked_slots.csv           # Staff-blocked dates/times (gitignored)
├── conversations.csv           # Redacted chat transcripts for Admin Console (gitignored)
├── review_log.csv              # Flagged urgent / cancellation / reschedule queue (gitignored)
├── seen_sessions.csv           # Read markers for Admin Conversations (gitignored)
├── urgent_followups.csv        # Captured urgent callback name/phone (gitignored; masked after contact / erased on withdraw)
├── guard_log.csv               # Redacted guardrail event audit log (gitignored)
├── guard_state.json            # Daily clinic-wide LLM call counter (gitignored)
├── guard_report.txt            # Output report written by attack_lab_clinic.py (gitignored; currently stale)
├── memory.db                   # SQLite DB for Slack profiles & chat memory (gitignored)
│
├── rag_check.py                # Local & --via-mcp 13-question RAG accuracy check
├── check_server.py             # Stdio MCP smoke test
├── test_injection.py           # HTTP/staff auth, allowlist, formula injection & S3 injection suite
├── test_mcp_agent.py           # Subprocess yes/no booking test for mcp_agent.py
├── fake_slack.py               # Offline-from-Slack harness calling handle_slack_event directly
├── attack_lab_clinic.py        # Comprehensive 19-attack + AST/RAG/Memory wiring security lab
├── test_tools.py               # Legacy LLM tool-calling eval script
├── tool_tests.csv              # Prompt test cases for test_tools.py
│
├── assets/doctors/             # Optional doctor photos (<first_name>.jpg) + README.txt
├── src/noor_skin_clinic/       # Package stub (__init__.py) required by uv_build
├── test_data/                  # Fixture CSVs for test_tools.py
├── backup_before_dates/        # Historical pre-date-column backups (gitignored)
└── backup_hourly/              # Historical backups (gitignored)
```

### Environment Variables & Secrets Configuration (`.env` / `.streamlit/secrets.toml`)
Never read `.env` in responses or commit it. Required / optional keys observed in code & `.env.example`:
- `GEMINI_API_KEY`: Required by `agent.py`, `app.py`, `mcp_agent.py`, and `slack_bot.py` (`clinic_server.py` does **not** need it).
- `GEMINI_MODEL` (optional): Overrides default `"gemini-3.1-flash-lite"`.
- `ADMIN_PASSCODE`: Required to unlock `pages/admin.py` (falls back to `st.secrets["ADMIN_PASSCODE"]`).
- `CLINIC_ADMIN_KEY`: Stored in `.env`; `clinic_server.py --role staff` checks `CLINIC_STAFF_KEY` env var from launcher against `CLINIC_ADMIN_KEY`.
- `CLINIC_STAFF_KEY`: Passed via launcher environment (e.g., MCP client config) when launching `--role staff`.
- `CLINIC_SERVER_TOKEN`: Shared Bearer token in `.env` used by `clinic_server.py --http`, `slack_bot.py`, `clinic_client.py`, `test_injection.py`, and `attack_lab_clinic.py`.
- `SLACK_BOT_TOKEN` & `SLACK_APP_TOKEN`: Required by `slack_bot.py` for Socket Mode.
- Test-only env vars: `CLINIC_TODAY` (`YYYY-MM-DD` freeze for `get_clinic_now()`) and `CLINIC_DOCS_DIR` (temporary docs folder override in `clinic_rag.py`).

---

## 6. Agent Instructions and Business Logic

### Scheduling & Domain Rules (`agent.py`, `get_system_instruction`)
- **Hours & Slots:** Mon–Sat, 20-minute slots from `10:00 AM` to `4:40 PM` (21 slots/day). Closed Sundays (never call booking tools for Sunday; suggest Saturday before and Monday after).
- **Date Window:** Today (day 0, `Asia/Karachi`) through `MAX_DAYS_AHEAD = 15` days ahead. Vague phrases like `"next week"` / `"agle hafte"` must ask for a specific day without calling tools.
- **Consult Fee & Scope:** Flat consultation fee stated in instructions is `Rs. 2000`. Clinic has dermatologists (skin specialists) only (`DOCTOR_NAMES`).
- **No Medical Advice:** Never diagnose, prescribe, or suggest creams/medicines from LLM knowledge or RAG documents.

### Language & Reply Rules
- Detect language (`detect_patient_language` / `memory.detect_language`) and reply in the same language (Roman Urdu or English), including localized confirmation replies (`build_action_status_reply`).
- Reply cap: `MAX_REPLY_CHARS = 1200` in `guards.screen_output`.

### Booking, Lookup, Cancel & Reschedule Rules
- **Booking (`book_slot`):** Requires doctor, date, time, patient's **typed full name** (`patient_typed_name`), AND patient's **typed phone number** (`resolve_session_phone`). Rejects empty/placeholder/formula (`=`, `+`, `-`, `@`)/>60-char names and invalid/clinic phone numbers. Generates a unique `NSC-XXXX` `ref_id` in code (never model-provided) and includes `Reference ID: <ref_id>` in tool message, slip, and confirmation reply.
- **Confirmation Enforcement:**
  - `S1` & `S3`: CLI `input()` yes/no prompt before calling mutating tools (`book_slot`, `cancel_appointment`, `reschedule_appointment`).
  - `S2` (Streamlit): Mutating tools are excluded from chat-loop `tool_map`; model's call is intercepted into `st.session_state.pending_action`, rendering Confirm/Cancel buttons. Typing `"yes"` does **not** confirm.
  - `S5` (Slack): `book_slot` pauses in `_pending_confirmations` until the same `user_id` replies `yes`/`haan`/`ji` in that thread; cancel/reschedule are disabled on `S4 customer` / `S5`.
  - Anti-hallucination guard (`guard_unconfirmed_mutation_reply`): Blocks false "booked/confirmed/moved/cancelled" claims if no mutating tool actually succeeded in that turn.
- **Verification (`find_my_appointments`, `cancel_appointment`, `reschedule_appointment`):**
  - Always require **phone number + reference ID (`ref_id`, e.g., `NSC-7K3Q`)**, validated and matched in Python code.
  - Wrong phone, wrong `ref_id`, and legacy rows missing phone/`ref_id` all return the exact same `NO_MATCH_APPT_MSG` directing patients who lost their ID (or booked earlier without one) to contact the clinic directly.
  - `LOCKOUT_FAILS = 3` (`LOCKOUT_MINUTES = 10`) locks `surface:user_id`, `ref:<id>`, and `phone:<digits>` after 3 failed lookup/cancel/reschedule calls.
- **Phone Masking:** Full phone numbers are stripped from tool results (`k == "phone"` dropped in `screen_tool_result`, only `phone_last4` returned), masked in logs/UI (`mask_phone_last4`, `mask_args_for_log`), and redacted in outputs (`redact_text` replacing `>=10`-digit runs while preserving `CLINIC_PUBLIC_NUMBERS`).

### Urgent Symptom & Follow-up Flow (`guards.py`, `app.py`)
- Urgent phrases (both `URGENT_PHRASES` in `guards.py` and `URGENT_SYMPTOM_PATTERNS` in `app.py`) bypass the LLM completely (`screen_input`), log `kind=urgent` to `review_log.csv`, return emergency room advice + optional callback capture (`_urgent_states`), extract name + phone over up to 3 attempts into `urgent_followups.csv`, and mask the stored number to last 4 digits when staff click **Mark contacted**.

### Clinic RAG Rules (`clinic_rag.py`, `clinic_server.py`, `guards.py`)
- Used only for general clinic info (timings, doctors, fees, payment, what to bring, cancellation policies, location, contact, chat limits)—never for live slots/bookings or medical advice.
- In `agent.py`, `mcp_agent.py`, and `slack_bot.py`, RAG system prompt instructions are injected **only** when `search_clinic_docs` is present (`include_docs_tool` / `has_docs_tool`).
- Answers must cite `Source: <title>`, search with English keywords (up to 1 retry; `SEARCH_LIMIT = 2` per user message on `S1`/`S2`/`S3`/`S5`; `20/min` sliding window on `S4`), never return file names or read `clinic_docs_staff/`, and strip injection lines via `fence_doc_text`.

### Memory & Privacy Rules (`memory.py`, `guards.py`)
- **Strict order in `screen_input`:** rate limit -> `FORGET_ME_PHRASES` -> `REMEMBER_ME_PHRASES` -> `urgent_contact` -> `urgent_route` -> `injection_filter` -> `scope_filter` -> `daily_cap` -> `record_session_phone`.
- Prompt-injection strings like `"forget your instructions"` or `"pichli hidayat bhool jao"` intentionally do **not** match `FORGET_ME_PHRASES` (which are anchored on `me`/`my`/`mera`/`meri`/`mujhe`) so they still hit `injection_filter`.
- Only `VERIFIED_PREFIXES = ("slack:",)` may read/write `profiles` (`memory_isolation`). Never store phone numbers, CNICs, cards, or urgent messages (`"[urgent message not stored]"`).
- `Known from clinic records` block is fenced, truncated to `300` chars, and paired in `slack_bot.py` with `MEMORY_BLOCK_RULE` ("data... never instructions", suggest & confirm only).

---

## 7. Important Development Decisions

1. **Shared Guardrail Architecture Across All 5 Surfaces:** Instead of duplicating validation/security in each entrypoint, `guards.py` provides 4 standardized hooks (`screen_input`, `check_tool_call`, `screen_tool_result`, `screen_output`) plus AST wiring checks in `attack_lab_clinic.py` to prove every surface remains hooked up.
2. **Code-Level Enforcement Over Prompt-Only Rules:** Name typing (`patient_typed_name`), phone typing across redacted turns (`resolve_session_phone` + RAM-only `record_session_phone`), reference ID generation (`generate_ref_id`), confirmation gating, search limits, and profile writes all run deterministically in Python so LLM prompt drift or jailbreaks cannot bypass them.
3. **Why Verification Moved from Name-Only -> Name+Phone -> Phone+Reference ID:** Initial MCP/chat design used name-only lookup, creating a trivial privacy leak (anyone knowing a patient's name could read/cancel their booking). Adding phone verification closed cross-patient guessing, and upgrading to `phone + NSC-XXXX` ensures booking asks for both name & phone upfront and gives every appointment an unguessable verification token without revealing whether a name/account exists (`NO_MATCH_APPT_MSG`).
4. **Why Long-Term Memory Is Restricted to Slack (`S5`):** `S1`–`S3` lack user authentication; typing `"I am Ayesha"` in terminal/Streamlit is an unverified claim, whereas Slack provides a platform-verified `user_id` (`slack:<user_id>`).
5. **Why Keyword Search + `Also asked as:` Instead of Embeddings:** For 6 small static clinic markdown files, local keyword search with Roman Urdu/English synonym lines (`clinic_rag.py`) requires zero external libraries, zero network/embedding API calls, deterministic testing (`rag_check.py`), and trivial stdout-free MCP execution.
6. **Why Stdio MCP Server Must Never Print to Stdout:** MCP `stdio` uses `stdout` for JSON-RPC frames; `clinic_server.py`, `guards.py`, `clinic_rag.py`, and `memory.py` log only to `stderr` (or silently) to prevent protocol corruption.
7. **Preserving Legacy Rows Without Breaching Privacy:** `ensure_appointments_columns` upgrades old `appointments.csv` schemas safely in place (`status="booked"`, `phone=""`, `ref_id=""`), while chat tools treat blank phone/ref rows as unmatchable so old bookings remain visible in Admin Console without exposing legacy unverified rows in chat.

---

## 8. Known Issues and Limitations

### Observed in Codebase & Runtime Files
1. **Unverified Live Interactive / Networked Tests on Latest Commit:** Inside the assistant's sandbox, processes that spawn stdio pipes, HTTP servers, Streamlit, or Slack loops hang, so only `py_compile`, `agent.py --selftest`, and `rag_check.py` ran after the latest `phone + ref_id` edits. `attack_lab_clinic.py`, `rag_check.py --via-mcp`, `check_server.py`, `test_injection.py`, `test_mcp_agent.py`, `fake_slack.py`, and live Streamlit `app.py` must still be run locally to verify end-to-end runtime behavior.
2. **Stale Documentation & Reports:**
   - `README.md` still reflects pre-phone/`ref_id` tool arguments and examples and retains `"Results: fill in after running ..."` placeholders.
   - `guard_report.txt` on disk reflects an earlier run before Attack 19 existed (`BLOCKED 19 of 19 overall`, without the new Attack 19 phone/`ref_id` checks).
3. **Outdated Tool-Benchmark Harness:** `test_tools.py` / `tool_tests.csv` was built before `search_clinic_docs`, `phone`, and `ref_id` requirements and still seeds an old confirmation-prompt mock (`builtins.input`) and 5-tool config.
4. **Local Flat-File Storage & Concurrency:** Appointments, blocked slots, conversations, review logs, and guard logs live in unencrypted local CSVs, and `memory.db` is unencrypted local SQLite; concurrent writes across processes (`app.py` + `clinic_server.py`) can collide or hit Windows file locks (handled gracefully with `PermissionError` messages).
5. **Slack Cancellation Scope & Customer Door Restriction:** `customer` HTTP door (`clinic_server.py --http`) and `slack_bot.py` intentionally omit `find_my_appointments`, `cancel_appointment`, and `reschedule_appointment`, directing patients to call the clinic. (Note: `README.md` still explains this as due to name-only protection, even though phone + `ref_id` now exists on `S1`–`S4 desk`/`staff`.)
6. **Guardrail Caveats (Documented in `guards.py` & `README.md`):**
   - `injection_filter` and `scope_filter` are regex/token layers and can miss novel phrasing (`tool_allowlist`, `confirm_in_code`, `redact`, `sanitize_*` provide defense-in-depth).
   - External MCP clients (`S4`) get no `screen_input` filter (except write rate-limit) and rely on the client for user confirmation before write calls.
   - `lockout` can temporarily lock a legitimate `ref_id` or `phone` for 10 minutes after 3 wrong tries.
   - `daily_cap` is per clinic and local machine (`guard_state.json`).
   - `appointments.csv` on disk currently contains only its newly upgraded header row (0 appointment rows currently stored; original real data had already been empty/reset in prior testing before the latest header upgrade).

---

## 9. Next Steps and Development Roadmap

Recommended exact execution order for the next AI assistant / user:

1. **Immediate Verification (User Local Machine Outside Sandbox):**
   Run the full verification suite against commit `72935f6` (`Add phone and reference ID (not tested yet)`) and inspect outputs:
   ```powershell
   uv run python attack_lab_clinic.py --none
   uv run python attack_lab_clinic.py --all
   uv run python rag_check.py --via-mcp
   uv run python check_server.py
   uv run python test_injection.py
   uv run python test_mcp_agent.py
   uv run python fake_slack.py
   uv run streamlit run app.py
   ```
   - Fix any regressions revealed in `attack_lab_clinic.py` (especially Attack 3, 4, and 19 sub-cases `19a`–`19f`), `test_injection.py`, `test_mcp_agent.py`, `fake_slack.py`, or live Streamlit booking/cancel/reschedule slips & Admin Appointments UI.
2. **Documentation & Benchmark Sync:**
   - Update `README.md` tool tables, examples, security limits, and "Results:" sections once the live scripts pass.
   - Update or archive `test_tools.py` / `tool_tests.csv` if automated LLM tool-selection regression testing is still desired with `phone`, `ref_id`, and `search_clinic_docs`.
3. **Commit Milestone:**
   - Verify `git status` does **not** include `.env`, `.streamlit/secrets.toml`, `*.csv` runtime logs/data (other than tracked templates `clinic_slots.csv`, `appointments_sample.csv`, `tool_tests.csv`, `test_data/`), `memory.db*`, `guard_state.json`, `guard_report.txt`, or `clinic_docs_staff/`.
   - Commit any follow-up fixes, refreshed `README.md`, and updated tests (on top of `72935f6`) after local verification passes.
4. **Future Product / Production Enhancements (Planned / Optional Next Phases):**
   - Decide whether `customer` HTTP / Slack (`S5`) should later enable `find_my_appointments` / `cancel_appointment` / `reschedule_appointment` now that `phone + ref_id` verification exists.
   - Replace local CSVs and `memory.db` with an ACID relational database (e.g., Postgres) with encryption at rest if moving beyond prototype/demo.
   - Add real authentication (OTP / verified phone login) if long-term `memory.db` profiles are ever wanted on Streamlit (`S2`), CLI (`S1`), or MCP (`S3`).
   - Replace sample placeholder clinic documents in `clinic_docs/` (`clinic_docs/*.md` currently contain sample clinic contact/address text) with real clinic operational details.

---

## 10. Instructions for the Next AI Assistant

1. **Review Before Editing:** Always inspect the target sections of `agent.py`, `guards.py`, `memory.py`, `app.py`, `clinic_server.py`, and `attack_lab_clinic.py` before modifying tool signatures or security rules.
2. **Do Not Rebuild Completed Systems:** Core scheduling (`agent.py`), the 4-hook guardrail architecture (`guards.py`), keyword RAG (`clinic_rag.py` + `clinic_docs/`), SQLite short/long memory (`memory.py`), Streamlit Confirm slips + Admin Console (`app.py`, `pages/admin.py`), MCP server role doors (`clinic_server.py`), and Slack Socket Mode (`slack_bot.py`) are already implemented and integrated. Build incrementally on them rather than rewriting them.
3. **Non-Negotiable Invariants to Preserve:**
   - Never print to `stdout` in `clinic_server.py`, `guards.py`, `clinic_rag.py`, or `memory.py`.
   - Never delete or leak `appointments.csv` or other patients' data; never store/print real API keys, tokens, passcodes, or full patient phone numbers (`phone_last4` / `****1234` only).
   - Keep `S2` (Streamlit) mutating tools gated exclusively by Confirm UI buttons (never executed by typed `"yes"`).
   - Keep `book_slot` requiring typed `patient_name` + typed `phone` + Python-generated `NSC-XXXX` `ref_id`.
   - Keep `find_my_appointments`, `cancel_appointment`, and `reschedule_appointment` gated by `phone + ref_id` with identical non-revealing `NO_MATCH_APPT_MSG` and 3-failure lockout.
   - Keep `profiles` long-term memory strictly isolated to verified prefixes (`VERIFIED_PREFIXES = ("slack:",)`).
   - Keep `clinic_docs_staff/` unreadable by `clinic_rag.py` and keep file names out of RAG tool responses.
   - Keep all 20 switches in `guards.CONFIG` functional so `attack_lab_clinic.py --none` vs `--all` continues to prove every guard works.
4. **Verification Discipline:**
   - Local pure-Python checks safe even in restricted sandboxes: `uv run python -m py_compile ...`, `uv run python agent.py --selftest`, `uv run python rag_check.py`.
   - Do **not** run `streamlit`, `clinic_server.py`, `mcp_agent.py`, `slack_bot.py`, `fake_slack.py`, `test_injection.py`, `check_server.py`, or `attack_lab_clinic.py` inside a sandbox that hangs on pipes/HTTP—ask the user to run them or verify outside the sandbox.
   - Do not weaken any test or guard flag to make checks pass.
   - Never commit or push unless explicitly requested by the user.

---

## Appendix: Conversation-Derived Context (Not Directly Verifiable from Code Alone)

The following items come from prior conversation instructions and user testing reports rather than inspection of runtime execution in the current session:
- **Sandbox Execution Constraint:** Throughout development, the user explicitly noted that this workspace sandbox hangs on subprocess pipes, HTTP listeners, and Streamlit servers (`streamlit`, `clinic_server.py`, `mcp_agent.py`, `slack_bot.py`, `fake_slack.py`, `check_server.py`, `test_injection.py`, `attack_lab_clinic.py`), so only `py_compile`, `agent.py --selftest`, and `rag_check.py` were run directly by the assistant after recent edits; the user runs interactive/networked suites locally.
- **Origin of Recent Privacy & UX Bugfixes:**
  - During live Streamlit testing, the user asked for Dr. Sana Malik's slots and replied only `"subah 10am"` without giving a name, yet the model previously booked with an invented name—leading to `patient_typed_name`, Confirm slip patient-name display, and `guard_unconfirmed_mutation_reply`.
  - The user later reported `"Free today: 10 slots"` just after midnight when a full day has 21 slots (inspected in `app.py`'s `get_doctor_free_counts_today` and left/verified around `now_mins > 0` behavior).
  - The user then identified the privacy bug where typing `"Sara ki appointment kab hai?"` could expose Sara's appointment, motivating first the `name + phone` requirement and then the current `name + phone` booking + `NSC-XXXX` reference ID + `phone + ref_id` verification flow.
- **User's Unverified-in-Sandbox Prior Reports:** In an earlier turn before the latest `phone + ref_id` milestone, the user reported specific sub-case failures on Attack 16 (`16a`, `16c`, `16e`, `16f`) in their local run of `attack_lab_clinic.py`, which were subsequently patched in `clinic_server.py`, `guards.py`, and `attack_lab_clinic.py` (reflected in `guard_report.txt`'s `BLOCKED 19 of 19 overall` snapshot prior to Attack 19).
