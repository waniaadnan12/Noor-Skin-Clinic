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
