from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
import asyncio
import json

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory store for incoming readings
readings = []
# Connected websocket clients
clients = set()
clients_lock = asyncio.Lock()

@app.get("/")
async def index():
    with open("web/index.html", "r") as f:
        return HTMLResponse(f.read())

@app.post("/v1/projects/{project}/databases/(default)/documents/readings")
async def ingest_reading(project: str, request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)

    # Accept both raw telemetry or Firestore-like document wrapper
    if isinstance(payload, dict) and "fields" in payload and isinstance(payload["fields"], dict):
        data = payload["fields"]
    else:
        data = payload

    # Normalize expected fields; simple pass-through
    readings.append({"project": project, "data": data})

    # Broadcast to websocket clients
    msg = json.dumps({"project": project, "data": data})
    async with clients_lock:
        to_remove = []
        for ws in clients:
            try:
                await ws.send_text(msg)
            except Exception:
                to_remove.append(ws)
        for ws in to_remove:
            clients.remove(ws)

    return JSONResponse({"status": "ok"})

@app.get("/v1/projects/{project}/databases/(default)/documents/readings")
async def list_readings(project: str):
    filtered = [r for r in readings if r["project"] == project]
    return JSONResponse(filtered)

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    async with clients_lock:
        clients.add(websocket)
    try:
        while True:
            # keep the connection alive; we don't expect client messages
            await websocket.receive_text()
    except WebSocketDisconnect:
        async with clients_lock:
            if websocket in clients:
                clients.remove(websocket)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
