"""FastAPI application with WebSocket broadcast and dual auth."""

import json

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from starlette.middleware.sessions import SessionMiddleware
from authlib.integrations.starlette_client import OAuth

from .config import get_api_key, get_secret_key, get_google_client_id, get_google_client_secret
from .db import init_db, get_db
from .rbac import UserInfo, Role
from .routes import servers, jobs, health
from .auth import router as auth_router

app = FastAPI(title="ftl2-servercraft-web")

app.add_middleware(SessionMiddleware, secret_key=get_secret_key())

oauth = OAuth()
oauth.register(
    name="google",
    client_id=get_google_client_id(),
    client_secret=get_google_client_secret(),
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)

security = HTTPBearer(auto_error=False)


# --- Dual auth dependency ---

async def verify_auth(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> UserInfo:
    if credentials and credentials.credentials == get_api_key():
        user = UserInfo(identity="worker", role=Role.WORKER)
        request.state.user = user
        return user

    email = request.session.get("user_email")
    if email:
        with get_db() as db:
            row = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not row:
            raise HTTPException(status_code=403, detail="User not registered")
        user = UserInfo(
            identity=email,
            role=row["role"],
            display_name=row["display_name"],
        )
        request.state.user = user
        return user

    raise HTTPException(status_code=401, detail="Not authenticated")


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

app.include_router(auth_router)
app.include_router(health.router, prefix="/api", dependencies=[Depends(verify_auth)])
app.include_router(servers.router, prefix="/api", dependencies=[Depends(verify_auth)])
app.include_router(jobs.router, prefix="/api", dependencies=[Depends(verify_auth)])
