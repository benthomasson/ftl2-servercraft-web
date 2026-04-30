"""Job queue endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..db import get_db
from ..models import JobCreate, JobUpdate, JobLogBatch
from ..rbac import Action, has_permission, require_action

router = APIRouter()


def _row_to_dict(row) -> dict:
    return dict(row) if row else None


@router.post("/jobs")
async def create_job(request: Request, body: JobCreate):
    user = request.state.user
    if body.command == "stop":
        if not has_permission(user.role, Action.STOP):
            raise HTTPException(status_code=403, detail="Not allowed to stop servers")
    else:
        if not has_permission(user.role, Action.LAUNCH):
            raise HTTPException(status_code=403, detail="Not allowed to launch jobs")

    with get_db() as db:
        # Verify server exists
        row = db.execute("SELECT name FROM servers WHERE name = ?", (body.server_name,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Server '{body.server_name}' not found")

        cursor = db.execute(
            "INSERT INTO jobs (server_name, command, params_json) VALUES (?, ?, ?)",
            (body.server_name, body.command, body.params_json),
        )
        job_id = cursor.lastrowid

    job = {"id": job_id, "server_name": body.server_name, "command": body.command, "status": "pending"}

    from ..app import manager
    await manager.broadcast({"type": "job_update", "job": job})

    return job


@router.get("/jobs", dependencies=[Depends(require_action(Action.READ))])
async def list_jobs(status: str | None = Query(None)):
    with get_db() as db:
        if status:
            rows = db.execute(
                "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC", (status,)
            ).fetchall()
        else:
            rows = db.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 50").fetchall()
        return [_row_to_dict(r) for r in rows]


@router.get("/jobs/{job_id}", dependencies=[Depends(require_action(Action.READ))])
async def get_job(job_id: int):
    with get_db() as db:
        row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")

        logs = db.execute(
            "SELECT message, created_at FROM job_logs WHERE job_id = ? ORDER BY id", (job_id,)
        ).fetchall()

        result = _row_to_dict(row)
        result["logs"] = [_row_to_dict(l) for l in logs]
        return result


@router.patch("/jobs/{job_id}", dependencies=[Depends(require_action(Action.UPDATE_JOB))])
async def update_job(job_id: int, body: JobUpdate):
    now = datetime.now(timezone.utc).isoformat()
    with get_db() as db:
        row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")

        updates = []
        params = []
        if body.status is not None:
            updates.append("status = ?")
            params.append(body.status)
            if body.status == "running":
                updates.append("started_at = ?")
                params.append(now)
            elif body.status in ("completed", "failed"):
                updates.append("completed_at = ?")
                params.append(now)
        if body.result_json is not None:
            updates.append("result_json = ?")
            params.append(body.result_json)

        if updates:
            params.append(job_id)
            db.execute(f"UPDATE jobs SET {', '.join(updates)} WHERE id = ?", params)

    job_data = {"id": job_id}
    if body.status is not None:
        job_data["status"] = body.status
    if body.result_json is not None:
        job_data["result_json"] = body.result_json

    from ..app import manager
    await manager.broadcast({"type": "job_update", "job": job_data})

    return {"id": job_id, "status": "ok"}


@router.post("/jobs/{job_id}/logs", dependencies=[Depends(require_action(Action.UPDATE_JOB))])
async def post_job_logs(job_id: int, body: JobLogBatch):
    with get_db() as db:
        row = db.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found")

        for msg in body.messages:
            db.execute("INSERT INTO job_logs (job_id, message) VALUES (?, ?)", (job_id, msg))

    from ..app import manager
    await manager.broadcast({"type": "job_log", "job_id": job_id, "messages": body.messages})

    return {"job_id": job_id, "count": len(body.messages)}
