"""Pydantic models for request/response validation."""

from pydantic import BaseModel


class ServerCreate(BaseModel):
    label: str
    script: str = "neoforge"
    ddns_hostname: str | None = None
    max_players: int = 20
    config_json: str | None = None


class ServerStatusUpdate(BaseModel):
    status: str | None = None
    ip_address: str | None = None
    player_count: int | None = None


class JobCreate(BaseModel):
    server_name: str
    command: str
    params_json: str | None = None


class JobUpdate(BaseModel):
    status: str | None = None
    result_json: str | None = None


class JobLogBatch(BaseModel):
    messages: list[str]
