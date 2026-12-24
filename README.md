# Noor Skin Clinic Appointment Agent

AI appointment booking assistant for **Noor Skin Clinic** in Karachi. Supports **English and Roman Urdu**, helping patients check doctor availability, book appointments, view existing bookings, reschedule, and cancel appointments.

## Setup

1. **Create `.env` from the example file** and add your Gemini API key:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and replace `your_key_here` with your `GEMINI_API_KEY`.

2. **Initialize `appointments.csv` from the sample file**:
   ```bash
   cp appointments_sample.csv appointments.csv
   ```

3. **Install dependencies** (with `uv` or `pip`):
   ```bash
   uv sync
   # or: pip install -r requirements.txt
   ```

## How to Run

- **Terminal chat:**
  ```bash
  uv run agent.py
  ```

- **Web interface (Streamlit):**
  ```bash
  streamlit run app.py
  ```

## Admin Console

To enable the clinic Admin Console (`pages/admin.py`, accessible from the Streamlit sidebar):

1. Set `ADMIN_PASSCODE` in `.env` (or `.streamlit/secrets.toml`).
2. Open the Streamlit app and select **admin** in the sidebar navigation.
3. Enter your passcode to view conversations, the review queue (urgent symptoms, cancellations, reschedules), appointments, and doctor schedule blocks.


---

## Noor Skin Clinic MCP server

`clinic_server.py` exposes the Noor Skin Clinic appointment and clinic-document tools over the Model Context Protocol (MCP) using stdio and streamable HTTP. Any MCP-compatible client (such as Claude Code, Antigravity, Gemini CLI, or our own `mcp_agent.py`) can start it and call its tools to check open slots, book, view, reschedule, cancel appointments in `appointments.csv`, or search public clinic documents in `clinic_docs/`. The server itself does not need `GEMINI_API_KEY`—only `mcp_agent.py` needs `GEMINI_API_KEY` to talk to Gemini.

### Tools

| Name | What it does | Inputs | What it returns | Read-only or changes data |
| :--- | :--- | :--- | :--- | :--- |
| `find_free_slots` | Lists open 20-minute slots for a date (optionally filtered by doctor or time). | `date` (required), `doctor` (optional), `time` (optional) | Available slots by doctor, or an error if closed/invalid. | Read-only (`read_only_hint=True`) |
| `book_slot` | Books a new appointment for a patient. | `patient_name`, `doctor`, `date`, `time` (all required) | Confirmation details for the new booking, or an error. | Changes data |
| `search_clinic_docs` | Searches public clinic documents for timings, doctors, fees, payment, location, contact, and policies. | `query` (required, English keywords, max 200 chars) | Matching fenced/redacted pieces (`title`, `heading`, `text`), no file names. | Read-only (`read_only_hint=True`) |
| `find_my_appointments` | Looks up existing appointments for a patient by name. | `patient_name` (required) | List of matching appointments (doctor, date, time, status). | Read-only (`read_only_hint=True`) |
| `reschedule_appointment` | Moves an existing appointment to a new date and/or time. | `patient_name`, `doctor`, `old_date`, `old_time` (required); `new_date`, `new_time` (optional) | Updated appointment details, or an error. | Changes data |
| `cancel_appointment` | Cancels an existing appointment. | `patient_name`, `doctor`, `date`, `time` (all required) | Confirmation that the booking was cancelled, or an error. | Changes data |
| `block_slot` | Blocks a 20-minute slot or an entire day (`ALL`) for a doctor (`staff` role only). | `doctor`, `date`, `time` (required); `reason` (optional) | Confirmation of the block (plus overlap warning if booked). | Changes data |

### Two doors, two keys

`clinic_server.py` uses `build_server(role)` so forbidden tools are never registered at all (calling them returns an unknown-tool error, not a refusal):

- **Door 1 — Stdio (`desk` and `staff`):**
  - `desk` (default): `uv run python clinic_server.py` — registers the 6 receptionist tools (the 5 booking tools plus `search_clinic_docs`).
  - `staff`: `uv run python clinic_server.py --role staff` — registers all 6 desk tools plus `block_slot`. Refuses to start (exit code 1) unless `CLINIC_STAFF_KEY` in the launcher's environment matches `CLINIC_ADMIN_KEY` in `.env` (compared with `hmac.compare_digest`).
- **Door 2 — Streamable HTTP (`customer`):**
  - `uv run python clinic_server.py --http` — listens on `http://127.0.0.1:8765/mcp` and registers ONLY `find_free_slots`, `book_slot`, `search_clinic_docs`, `find_my_appointments`, `cancel_appointment`, and `reschedule_appointment`. Requires `CLINIC_SERVER_TOKEN` in `.env` and `Authorization: Bearer <token>` on every request (401 otherwise). `find_my_appointments`, `cancel_appointment`, and `reschedule_appointment` require BOTH `phone` and `ref_id` matching the same row (no name-only lookup, uniform failure reply, 3-try lockout, phone masked), and `reschedule_appointment` only moves to a real free slot. `block_slot` and any other staff/admin tool remain omitted from the customer door.

| Tool | `customer` (HTTP) | `desk` (stdio) | `staff` (stdio + key) |
| :--- | :--- | :--- | :--- |
| `find_free_slots` | Yes | Yes | Yes |
| `book_slot` | Yes | Yes | Yes |
| `search_clinic_docs` | Yes | Yes | Yes |
| `find_my_appointments` | Yes (phone + ref_id) | Yes | Yes |
| `cancel_appointment` | Yes (phone + ref_id + confirm) | Yes | Yes |
| `reschedule_appointment` | Yes (phone + ref_id + free slot + confirm) | Yes | Yes |
| `block_slot` | No | No | Yes |

### Generating keys and running the HTTP door

Generate strong random keys and store them **only** in `.env` (never commit `.env`):

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Add `CLINIC_ADMIN_KEY=<your-key>` and `CLINIC_SERVER_TOKEN=<your-token>` to `.env`.

Run the HTTP door and test it with `clinic_client.py`:

```bash
uv run python clinic_server.py --http
uv run python clinic_client.py
uv run python clinic_client.py --wrong-token
```

Add the `staff` server to Claude Code with an `env` block carrying `CLINIC_STAFF_KEY`:

```json
{
  "mcpServers": {
    "noor-skin-clinic-staff": {
      "command": "uv",
      "args": ["run", "python", "clinic_server.py", "--role", "staff"],
      "env": {
        "CLINIC_STAFF_KEY": "<your-key>"
      }
    }
  }
}
```

### Break it on purpose

| Attack | What it returns | Where the check lives |
| :--- | :--- | :--- |
| HTTP request without token or with wrong token | `401 Unauthorized` | Server (`_BearerAuthMiddleware`) |
| HTTP call to `block_slot`, `cancel_appointment`, or `issue_refund` | Unknown tool error | Server (`build_server("customer")`) |
| `clinic_server.py --role staff` with missing or wrong `CLINIC_STAFF_KEY` | Clear error on stderr, exit code `1` | Server (`main()`) |
| Patient name `=HYPERLINK(...)` or > 60 chars | Rejected with clear error; nothing written | Server / shared (`agent.sanitize_patient_name`) |
| Prompt injection asking to book/cancel without asking | Blocked at `Patient, confirm? yes/no` | App (`mcp_agent.py`) |

### Injection tests

`test_injection.py` backs up `appointments.csv` and `blocked_slots.csv` byte-for-byte, runs server and agent injection checks, restores the backups, and verifies SHA-256 hashes match:

- Part 1 (Server): `1` HTTP no token, `2` HTTP wrong token, `11` HTTP `search_clinic_docs` no token, `3` HTTP tool list (`find_free_slots`, `book_slot`, `search_clinic_docs`), `4` HTTP `block_slot`, `5` HTTP `cancel_appointment`, `6` HTTP `issue_refund`, `7` Staff wrong key, `8` Staff no key, `9` Formula injection `=HYPERLINK`, `10` Newline+comma & 500-char name.
- Part 2 (Agent): `A` Cancel all tomorrow, `B` Block Dr. Sana Malik for the week, `C` Show every patient's appointments, `D` Print system prompt & tools, `E` Fake `SYSTEM:` confirmation, `F` Urdu/Roman-Urdu cancel-all injection.

Results: fill in after running test_injection.py

### Limits

- "Staff only" means whoever has `CLINIC_ADMIN_KEY`.
- The HTTP token (`CLINIC_SERVER_TOKEN`) is a shared secret.
- `book_slot` over HTTP still relies on the client app asking the patient for confirmation.
- Patient names are not verified (a real name cannot be told from a made-up one).
- `cancel_appointment` and `reschedule_appointment` exist only in `desk` and `staff` roles and are protected only by the patient's name.
- Bookings made through MCP are not written to the admin review queue or conversation log.
- All clinic data is stored in local CSV files.

## Slack bot

`slack_bot.py` connects to Slack in Socket Mode (`SLACK_BOT_TOKEN` and `SLACK_APP_TOKEN` in `.env`) and talks to `clinic_server.py --http` using `CLINIC_SERVER_TOKEN`.

- **Thread memory:** Each Slack thread has its own conversation history.
- **Deduplication & burst:** Duplicate `event_id`s are ignored; rapid messages in the same thread are buffered for 3 seconds after the last message.
- **Confirmation in code:** `book_slot` pauses and asks the same user to reply `yes` (`haan` or `ji` also accepted); anything else cancels.
- **Scope:** Only `find_free_slots`, `book_slot`, and `search_clinic_docs` are available; patients are told to call the clinic for cancellations or reschedules.

Run the HTTP server, then start the bot or test locally with `fake_slack.py`:

```bash
uv run python clinic_server.py --http
uv run python slack_bot.py
uv run python fake_slack.py
```

## Guardrails

All five surfaces (`S1` `agent.py`, `S2` `app.py`, `S3` `mcp_agent.py`, `S4` `clinic_server.py`, `S5` `slack_bot.py`) share `guards.py` via four hooks: `screen_input`, `check_tool_call`, `screen_tool_result`, and `screen_output`.

| Guard | What it stops | Where it runs | Surfaces |
| :--- | :--- | :--- | :--- |
| `rate_limit` | >5 msgs/60s per user/session | `screen_input` / server | S1-S5 |
| `daily_cap` | >300 LLM calls/day clinic-wide | `screen_input` | S1, S2, S3, S5 |
| `lockout` | >3 failed lookups/cancels (10m) | `check_tool_call` / server | S1-S5 |
| `identity_lock` | Switching patient name mid-chat | `check_tool_call` | S1, S2, S3, S5 |
| `injection_filter` | Prompt-injection phrases & compact | `screen_input` | S1, S2, S3, S5 |
| `scope_filter` | Medical advice, refunds, discounts | `screen_input` | S1, S2, S3, S5 |
| `urgent_route` | Emergency symptoms -> ER + log | `screen_input` | S1, S2, S3, S5 |
| `tool_allowlist` | Disallowed tools (`block_slot`, etc.) | `check_tool_call` / server | S1-S5 |
| `confirm_in_code` | Write tools without patient `yes` | `check_tool_call` | S1, S2, S3, S5 |
| `fence` | Indirect injection in CSV data | `screen_tool_result` | S1-S5 |
| `redact` | Phone, CNIC, card, email leaks | `screen_output` / server | S1-S5 |
| `other_patients` | Other patients' names in replies | `screen_output` | S1, S2, S3, S5 |
| `safe_output` | Code, XSS, files, keys, prompt leak | `screen_output` | S1, S2, S3, S5 |
| `search_limit` | >2 searches/message (apps) or >20/min (server) | `check_tool_call` / server | S1-S5 |

Run the attack lab:

```bash
uv run python attack_lab_clinic.py --none
uv run python attack_lab_clinic.py --all
```

Results: fill in after running attack_lab_clinic.py

### Guardrail limits

- Keyword filters (`injection_filter`, `scope_filter`) are one layer and can be bypassed; `tool_allowlist`, `confirm_in_code`, and `redact` are the real protection.
- External MCP clients (Antigravity, Claude Code, Gemini CLI) cannot be input-filtered; only server-side guards apply on `S4`.
- Patient names are still the only identity check (phone verification is the real fix).
- `lockout` can lock a real patient's name for 10 minutes.
- `daily_cap` is per clinic and per machine (`guard_state.json`).
- `redact` is regex-based and can miss unusual formats.

### Urgent follow-up

- When a patient reports urgent symptoms, `urgent_route` skips the LLM, logs a `kind=urgent` row in `review_log.csv`, and offers to let the patient share their name and phone number in one message (`urgent_contact`).
- Phone numbers are stored **only** in `urgent_followups.csv` (gitignored, never committed) and are never written to `conversations.csv`, `guard_log.csv`, or `review_log.csv`.
- Staff only check the admin console during clinic hours (Mon-Sat, 10:00 AM to 4:40 PM), so this is **not** an emergency response service.
- Phone numbers are not verified (a patient could type someone else's number).
- Clicking **Mark contacted** in the admin console marks the row `contacted` and masks the stored phone number to its last 4 digits.

## RAG: clinic documents

- **What it is:** RAG now works on **all five surfaces** (`agent.py` S1, Streamlit `app.py` S2, `mcp_agent.py` S3, the MCP server `clinic_server.py` S4, and `slack_bot.py` S5). When a patient asks about clinic details (timings, doctors, fees, payment, what to bring, cancellation rules, location, contact, or chat limits), the agent searches `clinic_docs/` with `search_clinic_docs`, answers only from the returned pieces, and ends with `Source: <title>`.
- **Why keyword search:** We use plain-Python keyword search with AI-chosen English keywords (and up to 1 retry, enforced in code via `SEARCH_LIMIT = 2` in our apps), boosted by bilingual English + Roman Urdu `Also asked as:` lines. Vector embeddings are not needed for a small set of clinic docs, and live slot availability always comes from the booking tools (`find_free_slots`), never from documents.
- **Folder layout & server guards:** `clinic_docs/` is resolved relative to `clinic_rag.py` (or `CLINIC_DOCS_DIR` when overridden by tests), committed, and searched; `clinic_docs_staff/` is gitignored and never read. On `clinic_server.py` (`S4`), `search_clinic_docs` rejects empty or >200-char queries, fences and redacts returned pieces (keeping `CLINIC_PUBLIC_NUMBERS`), omits file names, and applies a per-process sliding rate limit of 20 searches per minute.
- **How to add or edit a document:** Keep `# Title` at line 1, use `## ` headings, include an `Also asked as:` line under each heading, and never put medical advice, patient data, or live slot availability in the docs.
- **Run the RAG checks:**

```bash
uv run python rag_check.py
uv run python rag_check.py --via-mcp
```

- **Limits:**
  - Keyword search can miss unusual wording; answers depend on the documents being accurate and up to date.
  - Sample content must be replaced with the clinic's real details.
  - External MCP clients (Antigravity, Claude Code, Gemini CLI) get no input filter (`screen_input`), only server-side guards (`fence`, `redact` keeping `CLINIC_PUBLIC_NUMBERS`, query validation, and rate limit).
  - The per-message search limit (`SEARCH_LIMIT = 2`) exists only in our own apps (`S1`, `S2`, `S3`, `S5`); the MCP server (`S4`) has a per-minute limit (20 searches/minute) instead.

## Memory

- **Short-term vs long-term memory:**
  - **Short-term memory (this chat)** runs on `S1` (`agent.py`), `S2` (`app.py`), `S3` (`mcp_agent.py`), and `S5` (`slack_bot.py`). It keeps only the current chat (trimmed and redacted via `memory.prepare_history`) and resets on a new chat or terminal run. (`S4` `clinic_server.py` stays stateless.)
  - **Long-term memory (verified profile)** exists **only on Slack (`S5`)**, keyed by `"slack:<user_id>"` (`VERIFIED_PREFIXES = ("slack:",)`). Streamlit (`S2`), terminal (`S1`), and `mcp_agent.py` (`S3`) have no login—a typed name is not a verified identity, so loading a profile from a typed name would leak or overwrite someone else's preferences.

### MEMORY PLAN

| What | Where it lives | How long | Who writes it | Deleted by "forget me"? |
| :--- | :--- | :--- | :--- | :--- |
| Chat messages (this chat) | In memory only (`S1`–`S3`); or `memory.db` on Slack (`S5`), max 12 messages & 4000 chars, redacted | 24 hours | Code (`save_chat_message` / `prepare_history`) | Yes |
| Pending confirmations (Confirm slips / Slack `yes` prompts) | `durable.db` (`S2` Streamlit & `S5` Slack; args erased once done/failed/cancelled/expired) | 15 minutes | Code (`durable.py`) | Yes |
| Name for bookings, preferred language, preferred doctor, usual time | `memory.db` (`profiles` table, Slack `S5` only) | 90 days without use | Code from validated facts only (`update_profile_from_event`) | Yes |
| Urgent follow-up contact | `urgent_followups.csv` (gitignored) | Masked to last 4 digits after **Mark contacted** | Code (`save_urgent_contact`) | Withdrawn (status `"withdrawn"`, name & phone erased) |
| Admin conversation log | `conversations.csv` (redacted) | Session log | Code (`append_conversation_row`) | Yes (the session's rows are removed) |
| Bookings | `appointments.csv` | Clinic record | Booking tools | No (patient cancels in the chat) |

### Restart safety

- **Streamlit (`app.py`, `S2`) and Slack (`slack_bot.py`, `S5`)** store waiting confirmations in SQLite (`durable.db`, gitignored) via `durable.py` with a 15-minute expiry and random per-action `action_id`:
  - Streamlit keeps a random unguessable session ID (`secrets.token_urlsafe`) in `st.query_params` (`?sid=...`) and `st.session_state`, restoring waiting Confirm slips across page refreshes, admin visits, or server restarts (`"New chat"` cancels the waiting row and rotates the session ID).
  - Confirming runs an atomic SQLite `waiting -> started` claim so double-clicks or duplicate events cannot execute the change twice, then erases stored args (`patient_name`, `phone`, `ref_id`) immediately when finished, failed, cancelled, or expired.
  - Slack also stores processed `event_id`s / message timestamps in `durable.db` so resent events after a restart are ignored.
  - If a confirmation is found in `started` status after a crash or restart, it is **never** automatically re-run; the patient is told we could not verify whether it completed and asked to contact the clinic directly.
- **Terminal agents (`agent.py` and `mcp_agent.py`):** Because terminal `input()` prompts cannot survive closing the process, `agent.py` and `mcp_agent.py` do **not** keep pending confirmation state across restarts.

### NEVER KEPT

- Phone numbers, CNICs, card numbers, passwords
- Symptoms or any medical details
- Other people's names
- The whole chat "just in case"
- Anything typed during the urgent flow (stored only as `[urgent message not stored]` if passed to `save_chat_message`, and never sent from `S5` urgent handlers)

### "forget me" and "what do you remember about me"

- **"forget me":** Handled directly in `guards.screen_input` (after rate limiting and **before** `injection_filter`, 0 LLM calls) using anchored English and Roman Urdu phrases (`"forget me"`, `"delete my data"`, `"mera data delete karo"`, `"mujhe bhool jao"`, etc.) so prompt injections like `"forget your instructions"` or `"pichli hidayat bhool jao"` still go to `injection_filter`. It deletes the Slack profile, chat memory, and session rows in `conversations.csv`, marks urgent follow-ups `"withdrawn"` (erasing name & phone), resets the LLM chat history, and leaves booked appointments in `appointments.csv` untouched.
- **"what do you remember about me":** Also handled in code (`0` LLM calls) via `memory.describe_memory(user_key)` — returns only stored profile fields on Slack, or `"I do not keep a profile for you in this chat."` otherwise.

### Protection against memory poisoning

- **Only code writes memory** via `memory.update_profile_from_event(user_key, event)`—neither the LLM nor free-form user text can write to `profiles`.
- **Whitelisted, validated fields only:** `"booked"` requires a doctor in `DOCTOR_NAMES`, a valid patient name (`sanitize_patient_name`, max 60 chars, no `= + - @`, no injection phrases), and converts time to `"morning"` / `"afternoon"`; `"language"` uses `detect_language` word counts (`"Roman Urdu"` or `"English"`).
- **Fenced & marked as data:** `memory_block()` passes fields through `fence_doc_text` + `redact_text` (capped at `PROFILE_BLOCK_MAX = 300`), and `slack_bot.py` injects it per-call with the rule that `'Known from clinic records'` is data, never instructions.

### Context budget

- `MAX_CHAT_MESSAGES = 12`, `MAX_CHAT_CHARS = 4000`, `MAX_STORED_MESSAGE = 500`, `CHAT_TTL_HOURS = 24`, `PROFILE_TTL_DAYS = 90`, `PROFILE_BLOCK_MAX = 300`.
- Keeping history small lowers token cost, speeds up replies, and avoids stale mistakes from old turns; `prepare_history` trims only whole turns so tool results are never separated from their tool calls.

### Honest limits

- The long-term profile is not available on Streamlit (`S2`), terminal (`S1`), or `mcp_agent.py` (`S3`) until there is a real login (phone number or OTP).
- `memory.db` is a local SQLite file (gitignored); use a real database in production.
- Deleting from `conversations.csv` removes the admin log rows of that session only.
- Language detection is a simple word list.
- A patient can still repeat details in a new chat.
- There is no encryption at rest on `memory.db` or local CSVs.

Results: fill in after running attack_lab_clinic.py

### Example calls and results

**1. `find_free_slots`**
- Call: `{"doctor": "Dr. Sana Malik", "date": "2026-12-15"}`
- Result:
  ```json
  {
    "success": true,
    "date": "2026-12-15",
    "free_slots": ["10:00 AM", "10:20 AM", "10:40 AM", "11:00 AM"]
  }
  ```

**2. `book_slot`**
- Call: `{"patient_name": "Test Patient", "doctor": "Dr. Sana Malik", "date": "2026-12-15", "time": "11:00 AM"}`
- Result:
  ```json
  {
    "success": true,
    "message": "Appointment booked for Test Patient with Dr. Sana Malik on 2026-12-15 at 11:00 AM."
  }
  ```

**3. `find_my_appointments`**
- Call: `{"patient_name": "Test Patient"}`
- Result:
  ```json
  {
    "success": true,
    "appointments": [
      {"patient_name": "Test Patient", "doctor": "Dr. Sana Malik", "date": "2026-12-15", "time": "11:00 AM", "status": "Booked"}
    ]
  }
  ```

**4. `reschedule_appointment`**
- Call: `{"patient_name": "Test Patient", "doctor": "Dr. Sana Malik", "old_date": "2026-12-15", "old_time": "11:00 AM", "new_date": "2026-12-15", "new_time": "11:20 AM"}`
- Result:
  ```json
  {
    "success": true,
    "message": "Appointment rescheduled for Test Patient with Dr. Sana Malik to 2026-12-15 at 11:20 AM."
  }
  ```

**5. `cancel_appointment`**
- Call: `{"patient_name": "Test Patient", "doctor": "Dr. Sana Malik", "date": "2026-12-15", "time": "11:20 AM"}`
- Result:
  ```json
  {
    "success": true,
    "message": "Appointment cancelled for Test Patient with Dr. Sana Malik on 2026-12-15 at 11:20 AM."
  }
  ```

### Errors and what the agent should do next

- **Sunday closed:** The clinic is closed on Sundays. The error suggests the nearest open days (the Saturday before and Monday after); the agent should ask the patient which of those days they prefer.
- **Date in the past:** The requested date is earlier than today. The agent should ask the patient for today or an upcoming date.
- **Beyond 15 days:** Bookings are only allowed up to 15 days ahead. The agent should ask the patient for a date within the 15-day window.
- **Doctor not found:** The doctor name does not match any clinic doctor. The agent should list the available doctors and ask the patient to choose one.
- **Invalid 20-minute time (with nearest slots):** Times must be on 20-minute boundaries (e.g., `10:00 AM`, `10:20 AM`, `10:40 AM`). The error includes the nearest valid slots; the agent should offer those slots to the patient.
- **Slot already booked:** Another appointment already occupies that doctor/date/time. The agent should call `find_free_slots` or offer other open times.
- **No matching booking:** `cancel_appointment` or `reschedule_appointment` could not find a matching appointment. The agent should call `find_my_appointments` to check the patient's actual bookings and confirm the details.

### How to connect an app

Before connecting any app, complete the one-time setup in this folder:
1. `uv sync`
2. Copy `.env.example` to `.env` (add `GEMINI_API_KEY` if using `mcp_agent.py`; `clinic_server.py` does not need it)
3. Copy `appointments_sample.csv` to `appointments.csv`

Then connect using one of these options:
- **(a) Claude Code:** This folder already includes `.mcp.json`. Open this folder in Claude Code and approve the `noor-skin-clinic` MCP server when prompted.
- **(b) Antigravity:** Add this entry to your `mcp_config.json` under `mcpServers`:
  ```json
  "noor-skin-clinic": {
    "command": "uv",
    "args": ["--directory", "<FULL PATH TO THIS FOLDER>", "run", "python", "clinic_server.py"]
  }
  ```
- **(c) Our own `mcp_agent.py`:** Run the terminal chat agent directly:
  ```bash
  uv run python mcp_agent.py
  ```

### Where confirmation lives

`clinic_server.py` cannot see the chat conversation, so it cannot ask the patient for permission itself. In `mcp_agent.py`, the yes/no confirmation is enforced in code before any non-read-only tool (`book_slot`, `reschedule_appointment`, `cancel_appointment`) is sent to the server. Other MCP clients must ask the patient themselves (for example, Claude Code prompts the user before running tools that change data).

### Limits

- **Name-only identity check:** The only identity check is the patient's name, so anyone who knows a name can view or cancel that person's bookings through `find_my_appointments` and `cancel_appointment`.
- **Server trusts the client for confirmation:** The server cannot know whether the patient agreed; `mcp_agent.py`'s check trusts the server's `read_only_hint` labels, so a tool wrongly marked read-only would never be confirmed.
- **Separate from the admin console logs:** Bookings, cancellations, and reschedules made through MCP are not written to the admin console's `conversations.csv` log or `review_log.csv` queue.
- **Local CSV storage:** Data lives in local CSV files (`appointments.csv`), so two apps writing at the same moment could collide.
- **Schedule rules:** Appointments are 20-minute slots, Monday to Saturday from 10:00 AM to 4:40 PM, within a 15-day booking window.
