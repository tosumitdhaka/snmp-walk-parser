from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.deps import UserPrincipal, get_current_user
from app.services import traps_service
from app.services.history import EventHistoryService
from app.services.realtime import broadcast_stats, broadcast_status
from app.services.state_store import get_state_store
from app.services.traps_service import TrapsError

router = APIRouter()


class TrapListenerBody(BaseModel):
    port: int = Field(1162, ge=1, le=65535)
    community: str = Field("public", min_length=1)
    resolve_mibs: bool = True


class TrapResolveMibsBody(BaseModel):
    resolve_mibs: bool


class TrapVarBindBody(BaseModel):
    oid: str = Field(..., min_length=1)
    type: str = Field(..., min_length=1)
    value: Any | None = None


class TrapSendBody(BaseModel):
    target: str = Field(..., min_length=1)
    port: int = Field(1162, ge=1, le=65535)
    community: str = Field("public", min_length=1)
    oid: str = Field(..., min_length=1)
    varbinds: list[TrapVarBindBody] = Field(default_factory=list)


class TrapReplayBody(BaseModel):
    host: str | None = Field(None, min_length=1)
    port: int | None = Field(None, ge=1, le=65535)
    community: str | None = Field(None, min_length=1)
    timeout: float | None = Field(None, gt=0, le=30)
    retries: int | None = Field(None, ge=0, le=5)


class TrapDecodeBody(BaseModel):
    payload: str = Field(..., min_length=1)
    encoding: str = Field("hex", pattern="^(hex|base64)$")
    source_host: str | None = Field(None, min_length=1)
    source_port: int | None = Field(None, ge=1, le=65535)


def _traps_http(exc: TrapsError):
    raise HTTPException(status_code=400, detail=str(exc)) from exc


def _ctx():
    from app.core.config import get_settings
    from app.services.runtime import get_runtime_service
    return get_settings(), get_state_store(), get_runtime_service()


@router.get("/traps/status")
async def get_trap_status(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    _s, state, rt = _ctx()
    return await traps_service.get_status(state=state, runtime_service=rt)


@router.post("/traps/start")
async def start_trap_listener(
    body: TrapListenerBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, rt = _ctx()
    try:
        return await traps_service.start_listener(
            port=body.port, community=body.community, resolve_mibs=body.resolve_mibs,
            settings=settings, state=state, runtime_service=rt,
        )
    except TrapsError as exc:
        _traps_http(exc)


@router.post("/traps/stop")
async def stop_trap_listener(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, state, rt = _ctx()
    try:
        return await traps_service.stop_listener(settings=settings, state=state, runtime_service=rt)
    except TrapsError as exc:
        _traps_http(exc)


@router.post("/traps/send")
async def send_trap(
    body: TrapSendBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    settings, _state, rt = _ctx()
    try:
        return await traps_service.send_trap(
            target=body.target,
            port=body.port,
            community=body.community,
            oid=body.oid,
            varbinds=[item.model_dump() for item in body.varbinds],
            settings=settings,
            runtime_service=rt,
        )
    except TrapsError as exc:
        _traps_http(exc)


@router.post("/traps/send-inform")
async def send_inform_route(
    body: TrapSendBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Send the notification as an Inform and wait for the acknowledgement."""
    del user
    settings, _state, rt = _ctx()
    try:
        return await traps_service.send_inform(
            target=body.target,
            port=body.port,
            community=body.community,
            oid=body.oid,
            varbinds=[item.model_dump() for item in body.varbinds],
            settings=settings,
            runtime_service=rt,
        )
    except TrapsError as exc:
        _traps_http(exc)


@router.post("/traps/replay/{event_id}")
async def replay_trap_event(
    event_id: int,
    body: TrapReplayBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Replay a stored notification event with optional target overrides."""
    del user
    settings, _state, rt = _ctx()
    try:
        return await traps_service.replay_event(
            event_id=event_id,
            host=body.host,
            port=body.port,
            community=body.community,
            timeout=body.timeout,
            retries=body.retries,
            settings=settings,
            runtime_service=rt,
        )
    except TrapsError as exc:
        _traps_http(exc)


@router.post("/traps/decode")
async def decode_trap_payload(
    body: TrapDecodeBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Decode an offline hex/base64 notification payload into PDU fields."""
    del user
    settings, _state, rt = _ctx()
    try:
        return await traps_service.decode_payload(
            payload=body.payload,
            encoding=body.encoding,
            source_host=body.source_host,
            source_port=body.source_port,
            settings=settings,
            runtime_service=rt,
        )
    except TrapsError as exc:
        _traps_http(exc)


@router.post("/traps/resolve-mibs")
async def set_resolve_mibs(
    body: TrapResolveMibsBody,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Update resolve_mibs preference live — no receiver restart needed."""
    del user
    from app.services.state_store import _TRAP_RESOLVE_MIBS_KEY
    settings, state, _rt = _ctx()
    state.set_value(_TRAP_RESOLVE_MIBS_KEY, bool(body.resolve_mibs))
    await broadcast_status(settings=settings)
    return {"resolve_mibs": bool(body.resolve_mibs)}


@router.get("/traps")
@router.get("/traps/")
def list_traps(
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    del user
    from app.core.config import get_settings
    return traps_service.list_events(
        state=get_state_store(),
        history_service=EventHistoryService(get_settings()),
        limit=limit,
        offset=offset,
    )


@router.delete("/traps")
@router.delete("/traps/")
async def clear_traps(
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, str]:
    del user
    settings, _state, rt = _ctx()
    result = await asyncio.to_thread(
        traps_service.clear_events,
        history_service=EventHistoryService(settings),
        runtime_service=rt,
    )
    await broadcast_stats(settings=settings)
    return result


@router.delete("/traps/{event_id}")
async def delete_trap_event(
    event_id: int,
    user: UserPrincipal = Depends(get_current_user),
) -> dict[str, Any]:
    """Delete a single received trap (RCV-12)."""
    del user
    settings, _state, rt = _ctx()
    try:
        result = await asyncio.to_thread(
            traps_service.delete_event,
            history_service=EventHistoryService(settings),
            event_id=event_id,
            runtime_service=rt,
        )
    except TrapsError as exc:
        _traps_http(exc)
    await broadcast_stats(settings=settings)
    return result
