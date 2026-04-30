"""Role-based access control definitions and permission checks."""

from dataclasses import dataclass
from enum import StrEnum

from fastapi import HTTPException, Request


class Action(StrEnum):
    READ = "read"
    LAUNCH = "launch"
    STOP = "stop"
    CREATE_SERVER = "create_server"
    DELETE_SERVER = "delete_server"
    UPDATE_SERVER_STATUS = "update_server_status"
    UPDATE_JOB = "update_job"


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    PLAYER = "player"
    WORKER = "worker"


@dataclass(frozen=True, slots=True)
class UserInfo:
    identity: str
    role: str
    display_name: str | None = None


ROLE_ACTIONS: dict[Role, frozenset[Action]] = {
    Role.OPERATOR: frozenset({
        Action.READ, Action.LAUNCH, Action.STOP, Action.CREATE_SERVER,
    }),
    Role.PLAYER: frozenset({
        Action.READ, Action.LAUNCH,
    }),
    Role.WORKER: frozenset({
        Action.READ, Action.LAUNCH, Action.STOP,
        Action.UPDATE_SERVER_STATUS, Action.UPDATE_JOB,
    }),
}


def has_permission(role: str, action: Action) -> bool:
    if role == Role.ADMIN:
        return True
    return action in ROLE_ACTIONS.get(role, frozenset())


def require_action(action: Action):
    async def _check(request: Request):
        user = request.state.user
        if not has_permission(user.role, action):
            raise HTTPException(
                status_code=403,
                detail=f"Role '{user.role}' lacks '{action}' permission",
            )
    return _check
