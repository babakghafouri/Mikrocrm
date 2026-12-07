import json
import os
from pathlib import Path
from typing import Annotated
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, SecretStr, TypeAdapter, ValidationError
from app.core import require_roles
from app.routeros import RouterOS

class RouterConfig(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    label: str = Field(min_length=1, max_length=100)
    url: str
    username: str = Field(min_length=1)
    password: SecretStr

def configurations():
    path = Path(os.getenv("CRM_ROUTERS_FILE", "/run/mikrocrm/routers.json"))
    try:
        try:
            data = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        rows = TypeAdapter(list[RouterConfig]).validate_json(data)
        if len({r.id for r in rows}) != len(rows):
            raise ValueError("duplicate router ID")
        return rows
    except (OSError, ValueError, ValidationError):
        raise HTTPException(503, "Router configuration unavailable") from None

api = APIRouter(prefix="/api/crm/routers", dependencies=[Depends(require_roles("admin","manager","support"))])

@api.get("")
def routers(configs: Annotated[list[RouterConfig], Depends(configurations)]):
    return [{"id": r.id, "label": r.label} for r in configs]

def projected(data, fields):
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        raise ValueError("Unexpected router response")
    return [{k: row[k] for k in fields if k in row and isinstance(row[k], (str, bool, int))} for row in data]

def singleton(data, fields):
    if isinstance(data, dict):
        data = [data]
    rows = projected(data, fields)
    if len(rows) != 1:
        raise ValueError("Unexpected router response")
    return rows[0]

@api.get("/{router_id}/snapshot")
def snapshot(router_id: str, configs: Annotated[list[RouterConfig], Depends(configurations)]):
    config = next((r for r in configs if r.id == router_id), None)
    if config is None:
        raise HTTPException(404, "Router not found")
    try:
        with RouterOS(config.url, config.username, config.password.get_secret_value()) as client:
            return {"id": config.id, "identity": singleton(client.identity(), ("name",)), "resource": singleton(client.resource(), ("version",)), "users": projected(client.users(), (".id","name","disabled")), "profiles": projected(client.profiles(), (".id","name","validity","starts-when"))}
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "Router unavailable or unexpected response") from None
