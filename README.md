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

`clinic_server.py` exposes the Noor Skin Clinic appointment tools over the Model Context Protocol (MCP) using stdio. Any MCP-compatible client (such as Claude Code, Antigravity, or our own `mcp_agent.py`) can start it and call its 5 tools to check open slots, book, view, reschedule, or cancel appointments in `appointments.csv`. The server itself does not need `GEMINI_API_KEY`—only `mcp_agent.py` needs `GEMINI_API_KEY` to talk to Gemini.

### Tools

| Name | What it does | Inputs | What it returns | Read-only or changes data |
| :--- | :--- | :--- | :--- | :--- |
| `find_free_slots` | Lists open 20-minute slots for a date (optionally filtered by doctor or time). | `date` (required), `doctor` (optional), `time` (optional) | Available slots by doctor, or an error if closed/invalid. | Read-only (`read_only_hint=True`) |
| `book_slot` | Books a new appointment for a patient. | `patient_name`, `doctor`, `date`, `time` (all required) | Confirmation details for the new booking, or an error. | Changes data |
| `find_my_appointments` | Looks up existing appointments for a patient by name. | `patient_name` (required) | List of matching appointments (doctor, date, time, status). | Read-only (`read_only_hint=True`) |
| `reschedule_appointment` | Moves an existing appointment to a new date and/or time. | `patient_name`, `doctor`, `old_date`, `old_time` (required); `new_date`, `new_time` (optional) | Updated appointment details, or an error. | Changes data |
| `cancel_appointment` | Cancels an existing appointment. | `patient_name`, `doctor`, `date`, `time` (all required) | Confirmation that the booking was cancelled, or an error. | Changes data |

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
