"""FastAPI application with WebSocket broadcast."""

import json

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from .config import get_api_key
from .db import init_db
from .routes import servers, jobs, health

app = FastAPI(title="ftl2-servercraft-web")
security = HTTPBearer()


# --- Auth dependency ---

async def verify_api_key(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if credentials.credentials != get_api_key():
        raise HTTPException(status_code=401, detail="Invalid API key")
    return credentials.credentials


# --- WebSocket manager ---

class ConnectionManager:
    def __init__(self):
        self.active: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active.append(websocket)

    def disconnect(self, websocket: WebSocket):
        self.active.remove(websocket)

    async def broadcast(self, message: dict):
        data = json.dumps(message)
        for ws in list(self.active):
            try:
                await ws.send_text(data)
            except Exception:
                self.active.remove(ws)


manager = ConnectionManager()


@app.on_event("startup")
async def startup():
    init_db()


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


# --- Register routers ---

app.include_router(health.router, prefix="/api", dependencies=[Depends(verify_api_key)])
app.include_router(servers.router, prefix="/api", dependencies=[Depends(verify_api_key)])
app.include_router(jobs.router, prefix="/api", dependencies=[Depends(verify_api_key)])
