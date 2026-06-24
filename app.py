import json
import io
import math
import os
import random
import time
from dataclasses import dataclass
from typing import Any, Optional

import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from streamlit_autorefresh import st_autorefresh

try:
    import google.generativeai as genai
except Exception:
    genai = None


st.set_page_config(
    page_title="Energy Dashboard",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)


@dataclass
class Thresholds:
    temperature_min: float
    temperature_max: float
    humidity_min: float
    humidity_max: float
    voltage_min: float
    voltage_max: float
    current_max: float
    power_max: float


DEFAULT_THRESHOLDS = Thresholds(
    temperature_min=18.0,
    temperature_max=30.0,
    humidity_min=25.0,
    humidity_max=75.0,
    voltage_min=210.0,
    voltage_max=250.0,
    current_max=10.0,
    power_max=1800.0,
)


def init_state() -> None:
    st.session_state.setdefault("records", [])
    st.session_state.setdefault("alerts", [])
    st.session_state.setdefault("chat_messages", [
        {
            "role": "assistant",
            "content": (
                "Ask me about your current energy usage, likely bill, or how to reduce consumption. "
                "I will use the latest telemetry and recorded bill to answer."
            ),
        }
    ])
    st.session_state.setdefault("demo_seed", 42)
    st.session_state.setdefault("last_serial_signature", None)


def parse_data_line(line: str) -> Optional[dict[str, Any]]:
    line = line.strip()
    if not line.startswith("DATA {") or not line.endswith("}"):
        return None

    payload = line[len("DATA ") :]
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return None

    return normalize_record(data)


def normalize_record(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "timestamp_ms": int(data.get("timestamp_ms") or int(time.time() * 1000)),
        "temperature": float(data["temperature"]) if data.get("temperature") is not None else math.nan,
        "humidity": float(data["humidity"]) if data.get("humidity") is not None else math.nan,
        "motion": bool(data.get("motion", False)),
        "relay_on": bool(data.get("relay_on", False)),
        "voltage": float(data["voltage"]) if data.get("voltage") is not None else math.nan,
        "current": float(data["current"]) if data.get("current") is not None else math.nan,
        "power": float(data["power"]) if data.get("power") is not None else math.nan,
        "energy": float(data["energy"]) if data.get("energy") is not None else math.nan,
    }


def records_to_frame(records: list[dict[str, Any]]) -> pd.DataFrame:
    if not records:
        return pd.DataFrame(
            columns=[
                "timestamp_ms",
                "temperature",
                "humidity",
                "motion",
                "relay_on",
                "voltage",
                "current",
                "power",
                "energy",
            ]
        )

    frame = pd.DataFrame(records)
    frame["timestamp"] = pd.to_datetime(frame["timestamp_ms"], unit="ms")
    return frame.sort_values("timestamp")


def generate_demo_record(last_record: Optional[dict[str, Any]]) -> dict[str, Any]:
    rng = random.Random(st.session_state.demo_seed + int(time.time() // 2))
    if last_record is None:
        energy = 12.0
        return normalize_record(
            {
                "timestamp_ms": int(time.time() * 1000),
                "temperature": 26.0,
                "humidity": 49.0,
                "motion": False,
                "relay_on": False,
                "voltage": 228.0,
                "current": 1.6,
                "power": 360.0,
                "energy": energy,
            }
        )

    temperature = max(15.0, min(42.0, last_record["temperature"] + rng.uniform(-0.4, 0.6)))
    humidity = max(20.0, min(82.0, last_record["humidity"] + rng.uniform(-1.8, 1.4)))
    voltage = max(205.0, min(248.0, last_record["voltage"] + rng.uniform(-0.8, 0.8)))
    current = max(0.2, min(12.0, last_record["current"] + rng.uniform(-0.1, 0.25)))
    power = max(40.0, min(2600.0, current * voltage + rng.uniform(-20.0, 20.0)))
    motion = rng.random() > 0.8 or (last_record["motion"] and rng.random() > 0.4)
    relay_on = motion or (last_record["relay_on"] and rng.random() > 0.25)
    if last_record["energy"] is None or math.isnan(last_record["energy"]):
        energy = 12.0
    else:
        energy = float(last_record["energy"] + power / 3600.0)

    return normalize_record(
        {
            "timestamp_ms": int(time.time() * 1000),
            "temperature": temperature,
            "humidity": humidity,
            "motion": motion,
            "relay_on": relay_on,
            "voltage": voltage,
            "current": current,
            "power": power,
            "energy": energy,
        }
    )


def append_record(record: dict[str, Any]) -> None:
    records = st.session_state.records
    if not records or records[-1]["timestamp_ms"] != record["timestamp_ms"]:
        records.append(record)
        st.session_state.records = records[-500:]


def read_serial_records(port: str, baud_rate: int, limit: int = 50) -> list[dict[str, Any]]:
    if not port:
        return []

    collected: list[dict[str, Any]] = []
    try:
        with serial.Serial(port, baud_rate, timeout=0.15) as connection:
            deadline = time.time() + 1.2
            while time.time() < deadline and len(collected) < limit:
                raw = connection.readline().decode("utf-8", errors="ignore").strip()
                if not raw:
                    continue
                record = parse_data_line(raw)
                if record is None:
                    continue
                signature = (record["timestamp_ms"], record["temperature"], record["humidity"], record["power"])
                if signature == st.session_state.last_serial_signature:
                    continue
                st.session_state.last_serial_signature = signature
                collected.append(record)
    except Exception as exc:
        st.session_state.alerts.append(f"Serial read failed: {exc}")

    return collected


def load_uploaded_records(uploaded_file) -> list[dict[str, Any]]:
    if uploaded_file is None:
        return []

    content = uploaded_file.read().decode("utf-8", errors="ignore")
    collected: list[dict[str, Any]] = []

    if uploaded_file.name.lower().endswith(".csv"):
        frame = pd.read_csv(io.StringIO(content))
        for _, row in frame.iterrows():
            collected.append(
                normalize_record(
                    {
                        "timestamp_ms": int(row.get("timestamp_ms", int(time.time() * 1000))),
                        "temperature": row.get("temperature"),
                        "humidity": row.get("humidity"),
                        "motion": bool(row.get("motion", False)),
                        "relay_on": bool(row.get("relay_on", False)),
                        "voltage": row.get("voltage"),
                        "current": row.get("current"),
                        "power": row.get("power"),
                        "energy": row.get("energy"),
                    }
                )
            )
        return collected

    for line in content.splitlines():
        record = parse_data_line(line)
        if record is not None:
            collected.append(record)
    return collected


def build_alerts(record: dict[str, Any], thresholds: Thresholds) -> list[str]:
    alerts: list[str] = []

    temperature = record.get("temperature")
    humidity = record.get("humidity")
    voltage = record.get("voltage")
    current = record.get("current")
    power = record.get("power")

    if not math.isnan(temperature) and not (thresholds.temperature_min <= temperature <= thresholds.temperature_max):
        alerts.append(f"Temperature out of range: {temperature:.1f} C")
    if not math.isnan(humidity) and not (thresholds.humidity_min <= humidity <= thresholds.humidity_max):
        alerts.append(f"Humidity out of range: {humidity:.1f} %")
    if not math.isnan(voltage) and not (thresholds.voltage_min <= voltage <= thresholds.voltage_max):
        alerts.append(f"Voltage out of range: {voltage:.1f} V")
    if not math.isnan(current) and current > thresholds.current_max:
        alerts.append(f"Current too high: {current:.2f} A")
    if not math.isnan(power) and power > thresholds.power_max:
        alerts.append(f"Power too high: {power:.0f} W")

    if record.get("motion") and record.get("relay_on"):
        alerts.append("Motion detected and relay is active.")

    return alerts


def estimate_usage_cost(frame: pd.DataFrame, tariff: float) -> float:
    if frame.empty or "energy" not in frame.columns:
        return 0.0

    valid = frame["energy"].dropna()
    if valid.empty:
        return 0.0

    delta_kwh = max(0.0, float(valid.iloc[-1] - valid.iloc[0]))
    return delta_kwh * tariff


def local_projection(recorded_bill: float, frame: pd.DataFrame) -> str:
    if recorded_bill <= 0 or frame.empty:
        return "Add a bill value and live samples to generate a better forecast."

    span_hours = max(1.0, (frame["timestamp"].iloc[-1] - frame["timestamp"].iloc[0]).total_seconds() / 3600.0)
    avg_hourly_bill = recorded_bill / span_hours
    projected_7d = avg_hourly_bill * 24 * 7
    projected_30d = avg_hourly_bill * 24 * 30
    return (
        f"Current trend suggests roughly {projected_7d:.2f} over 7 days and {projected_30d:.2f} over 30 days "
        f"if usage stays similar."
    )


def build_gemini_prompt(frame: pd.DataFrame, recorded_bill: float, tariff: float, user_query: str) -> str:
    latest = frame.iloc[-1] if not frame.empty else None
    usage_cost = estimate_usage_cost(frame, tariff)
    projection = local_projection(recorded_bill, frame)
    recent_rows = []
    if not frame.empty:
        recent_frame = frame.tail(12).copy()
        recent_frame["timestamp"] = recent_frame["timestamp"].astype(str)
        recent_rows = recent_frame[
            ["timestamp", "temperature", "humidity", "motion", "relay_on", "voltage", "current", "power", "energy"]
        ].to_dict(orient="records")

    latest_payload = latest.to_dict() if latest is not None else {}
    if latest_payload.get("timestamp") is not None:
        latest_payload["timestamp"] = str(latest_payload["timestamp"])

    return f"""
You are an energy efficiency assistant for a home dashboard.

The dashboard is connected to an ESP32-based monitoring system.
The latest recorded bill value is {recorded_bill:.2f}.
The tariff is {tariff:.4f} per kWh.
The local usage estimate from the PZEM readings is {usage_cost:.2f}.

Use the user's question plus the telemetry to answer with exactly two sections:
1. Better energy habits
2. Predicted energy bills

Keep the answer practical, concise, and specific.
If you mention a bill forecast, base it on the recorded bill, the usage estimate, and the recent trend.
If the user asks a general question, still include both sections.

Recent telemetry rows:
{json.dumps(recent_rows, indent=2)}

Latest reading:
{json.dumps(latest_payload, indent=2, default=str)}

Local projection:
{projection}

User question:
{user_query}
""".strip()


def gemini_response(prompt: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or genai is None:
        return (
            "Better energy habits:\n"
            "- Shift high-load appliances away from peak usage windows.\n"
            "- Keep the relay controlled loads on shorter duty cycles.\n\n"
            "Predicted energy bills:\n"
            "- I could not call Gemini because GEMINI_API_KEY is missing.\n"
            "- Based on the current trend, the bill should be projected using the live tariff and PZEM energy delta."
        )

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("gemini-1.5-flash")
    response = model.generate_content(prompt)
    return getattr(response, "text", "No response received from Gemini.")


init_state()

refresh_seconds = st.sidebar.slider("Auto-refresh interval (seconds)", 2, 15, 4)
st_autorefresh(interval=refresh_seconds * 1000, key="dashboard_refresh")

st.sidebar.header("Data source (WiFi)")
backend_host = st.sidebar.text_input("Backend host", value=os.getenv("BACKEND_HOST", "http://localhost:8000"))
project_id = st.sidebar.text_input("Project ID", value=os.getenv("PROJECT_ID", "demo"))
fetch_interval = st.sidebar.number_input("Fetch interval (seconds)", min_value=1, max_value=60, value=4)

st.sidebar.header("Bill context")
recorded_bill = st.sidebar.number_input("Current recorded bill", min_value=0.0, value=1500.0, step=50.0)
tariff = st.sidebar.number_input("Tariff per kWh", min_value=0.0, value=8.0, step=0.25)

st.sidebar.header("Alert thresholds")
thresholds = Thresholds(
    temperature_min=st.sidebar.number_input("Temperature min", value=DEFAULT_THRESHOLDS.temperature_min),
    temperature_max=st.sidebar.number_input("Temperature max", value=DEFAULT_THRESHOLDS.temperature_max),
    humidity_min=st.sidebar.number_input("Humidity min", value=DEFAULT_THRESHOLDS.humidity_min),
    humidity_max=st.sidebar.number_input("Humidity max", value=DEFAULT_THRESHOLDS.humidity_max),
    voltage_min=st.sidebar.number_input("Voltage min", value=DEFAULT_THRESHOLDS.voltage_min),
    voltage_max=st.sidebar.number_input("Voltage max", value=DEFAULT_THRESHOLDS.voltage_max),
    current_max=st.sidebar.number_input("Current max", value=DEFAULT_THRESHOLDS.current_max),
    power_max=st.sidebar.number_input("Power max", value=DEFAULT_THRESHOLDS.power_max),
)

st.title("Smart Energy Dashboard")
st.caption("Live telemetry, threshold alerts, and a Gemini-powered energy assistant.")

def fetch_backend_records(host: str, project: str) -> list[dict[str, Any]]:
    try:
        url = f"{host.rstrip('/')}/v1/projects/{project}/databases/(default)/documents/readings"
        resp = requests.get(url, timeout=2.0)
        resp.raise_for_status()
        data = resp.json()
        # backend returns list of {project,data}
        records = []
        if isinstance(data, list):
            for item in data:
                d = item.get("data") or item.get("data", {})
                # if fields wrapper exists, use it
                if isinstance(d, dict) and d.get("fields"):
                    d = d["fields"]
                records.append(normalize_record(d))
        return records
    except Exception as exc:
        st.session_state.alerts.append(f"Backend fetch failed: {exc}")
        return []


# Poll backend and replace records
new_records = fetch_backend_records(backend_host, project_id)
if new_records:
    st.session_state.records = new_records[-500:]

frame = records_to_frame(st.session_state.records)
latest = frame.iloc[-1] if not frame.empty else None

if latest is not None:
    current_alerts = build_alerts(latest.to_dict(), thresholds)
    for alert in current_alerts:
        if alert not in st.session_state.alerts:
            st.session_state.alerts.append(alert)

if st.session_state.alerts:
    for alert in st.session_state.alerts[-5:]:
        st.warning(alert)

col1, col2, col3, col4 = st.columns(4)
if latest is not None:
    with col1:
        st.metric("Temperature", f"{latest['temperature']:.1f} C")
    with col2:
        st.metric("Humidity", f"{latest['humidity']:.1f} %")
    with col3:
        st.metric("Power", f"{latest['power']:.0f} W")
    with col4:
        st.metric("Energy", f"{latest['energy']:.2f} kWh")
else:
    for column, label in zip([col1, col2, col3, col4], ["Temperature", "Humidity", "Power", "Energy"]):
        with column:
            st.metric(label, "No data")

st.subheader("Live trends")
if not frame.empty:
    chart_frame = frame.set_index("timestamp")
    left, right = st.columns(2)
    with left:
        st.plotly_chart(
            px.line(chart_frame, y=["temperature", "humidity"], title="Environment"),
            use_container_width=True,
        )
        st.plotly_chart(
            px.line(chart_frame, y=["voltage", "current"], title="Electrical load"),
            use_container_width=True,
        )
    with right:
        st.plotly_chart(
            px.line(chart_frame, y=["power", "energy"], title="Consumption"),
            use_container_width=True,
        )
        st.dataframe(frame.tail(10), use_container_width=True)
else:
    st.info("No telemetry yet. Choose Demo mode, connect a serial port, or upload a log file.")

st.subheader("Bill and forecast")
usage_cost = estimate_usage_cost(frame, tariff)
forecast_text = local_projection(recorded_bill, frame)
forecast_col1, forecast_col2 = st.columns(2)
with forecast_col1:
    st.metric("Estimated usage cost", f"{usage_cost:.2f}")
with forecast_col2:
    st.write(forecast_text)

st.subheader("Energy assistant")
if "pending_prompt" not in st.session_state:
    st.session_state.pending_prompt = ""

for message in st.session_state.chat_messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

user_query = st.chat_input("Ask about your bill, usage, or energy habits")
if user_query:
    st.session_state.chat_messages.append({"role": "user", "content": user_query})
    prompt = build_gemini_prompt(frame, recorded_bill, tariff, user_query)
    answer = gemini_response(prompt)
    st.session_state.chat_messages.append({"role": "assistant", "content": answer})
    st.rerun()
