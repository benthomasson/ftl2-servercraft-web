"""Server CRUD endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from ..db import get_db
from ..models import ServerCreate, ServerStatusUpdate
from ..rbac import Action, require_action

router = APIRouter()


def _row_to_dict(row) -> dict:
    return dict(row) if row else None


@router.get("/servers", dependencies=[Depends(require_action(Action.READ))])
async def list_servers():
    with get_db() as db:
        rows = db.execute("SELECT * FROM servers ORDER BY name").fetchall()
        return [_row_to_dict(r) for r in rows]


@router.get("/servers/{name}", dependencies=[Depends(require_action(Action.READ))])
async def get_server(name: str):
    with get_db() as db:
        row = db.execute("SELECT * FROM servers WHERE name = ?", (name,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Server not found")
        return _row_to_dict(row)


@router.put("/servers/{name}", dependencies=[Depends(require_action(Action.CREATE_SERVER))])
async def upsert_server(name: str, body: ServerCreate):
    now = datetime.now(timezone.utc).isoformat()
    with get_db() as db:
        db.execute(
            """INSERT INTO servers (name, label, script, ddns_hostname, max_players, config_json, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET
                 label=excluded.label, script=excluded.script,
                 ddns_hostname=excluded.ddns_hostname, max_players=excluded.max_players,
                 config_json=excluded.config_json, updated_at=excluded.updated_at""",
            (name, body.label, body.script, body.ddns_hostname, body.max_players, body.config_json, now),
        )

    # Broadcast update
    from ..app import manager
    await manager.broadcast({"type": "server_update", "server": {"name": name, **body.model_dump()}})

    return {"name": name, "status": "ok"}


@router.patch("/servers/{name}/status", dependencies=[Depends(require_action(Action.UPDATE_SERVER_STATUS))])
async def update_server_status(name: str, body: ServerStatusUpdate):
    with get_db() as db:
        row = db.execute("SELECT * FROM servers WHERE name = ?", (name,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Server not found")

        updates = []
        params = []
        if body.status is not None:
            updates.append("status = ?")
            params.append(body.status)
        if body.ip_address is not None:
            updates.append("ip_address = ?")
            params.append(body.ip_address)
        if body.player_count is not None:
            updates.append("player_count = ?")
            params.append(body.player_count)

        if updates:
            updates.append("updated_at = ?")
            params.append(datetime.now(timezone.utc).isoformat())
            params.append(name)
            db.execute(f"UPDATE servers SET {', '.join(updates)} WHERE name = ?", params)

    # Broadcast
    from ..app import manager
    update_data = {"name": name}
    if body.status is not None:
        update_data["status"] = body.status
    if body.ip_address is not None:
        update_data["ip_address"] = body.ip_address
    if body.player_count is not None:
        update_data["player_count"] = body.player_count
    await manager.broadcast({"type": "server_update", "server": update_data})

    return {"name": name, "status": "ok"}


@router.delete("/servers/{name}", dependencies=[Depends(require_action(Action.DELETE_SERVER))])
async def delete_server(name: str):
    with get_db() as db:
        row = db.execute("SELECT * FROM servers WHERE name = ?", (name,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Server not found")

        if row["status"] not in ("stopped", "error"):
            raise HTTPException(
                status_code=409,
                detail=f"Cannot delete server in '{row['status']}' state; stop it first",
            )

        db.execute(
            "DELETE FROM job_logs WHERE job_id IN (SELECT id FROM jobs WHERE server_name = ?)",
            (name,),
        )
        db.execute("DELETE FROM jobs WHERE server_name = ?", (name,))
        db.execute("DELETE FROM servers WHERE name = ?", (name,))

    from ..app import manager
    await manager.broadcast({"type": "server_delete", "server": {"name": name}})

    return {"name": name, "status": "deleted"}
