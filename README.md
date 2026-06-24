# Smart Energy Dashboard

This workspace now contains:
- `arduino.c`: ESP32-style firmware that logs sensor readings and emits structured `DATA {...}` JSON lines for the dashboard.
- `app.py`: a Streamlit dashboard with real-time charts, threshold alerts, and a Gemini-powered energy assistant.
This workspace contains a minimal end-to-end flow for collecting ESP32 telemetry and visualizing it:

- `arduino.c`: ESP32 firmware that reads sensors (DHT22, PIR, PZEM004T) and POSTs JSON telemetry to a backend URL over WiFi.
- `backend.py`: a small FastAPI ingestion service that accepts Firebase-like POSTs at `/v1/projects/{project}/databases/(default)/documents/readings`, stores recent readings in memory, and provides a simple WebSocket + HTML viewer at `/`.
- `web/index.html`: a tiny WebSocket UI that shows live messages from the backend.
- `app.py`: a Streamlit dashboard that polls the FastAPI backend for telemetry and visualises metrics, charts, alerts, and provides a Gemini-based assistant.
- `.env`: a place to store `GEMINI_API_KEY`, `BACKEND_HOST`, and `PROJECT_ID` for local testing.

Quick start
1. Install dependencies:
```bash
pip install -r requirements.txt
```
2. Populate `.env` with your keys and backend host (or export env vars):
```bash
# Example .env
GEMINI_API_KEY="your-key"
BACKEND_HOST=http://0.0.0.0:8000
PROJECT_ID=demo
```

3. Start the backend (receives ESP32 POSTs and serves a WebSocket viewer):
```bash
uvicorn backend:app --reload --host 0.0.0.0 --port 8000
```

4. Start the dashboard:
```bash
streamlit run app.py
```

5. Configure the ESP32 `arduino.c` with your WiFi credentials and the backend URL (see `BACKEND_URL` constant in the sketch), then flash the device. The ESP32 will POST telemetry to the backend; the dashboard polls the backend and displays those logs.

Notes and behavior
- The Streamlit dashboard no longer shows demo data by default; it fetches live logs from the backend. Use the `Demo` option in the sidebar only when intentionally testing simulated data.
- The FastAPI backend stores readings in memory (ephemeral). For production you should persist readings to a database.
- Sensitive data (API keys, WiFi credentials) should be kept out of source control — see `.gitignore` for the recommended ignored files.

If you'd like, I can wire the dashboard to use the backend WebSocket for lower-latency updates, or add persistent storage (SQLite/Postgres) for historical queries.

## Data input options

- Demo mode generates live sample telemetry.
- Serial port mode reads `DATA {...}` lines from the Arduino sketch output.
- Upload log mode accepts `.txt`, `.log`, or `.csv` telemetry files.

## Dashboard behavior

- Real-time analytics update on a configurable auto-refresh interval.
- Alerts fire when temperature, humidity, voltage, current, or power exceed the configured range.
- The assistant uses the latest telemetry plus the recorded bill input to suggest better habits and bill predictions.
