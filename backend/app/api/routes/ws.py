from __future__ import annotations

import asyncio
import logging
import os
from urllib.parse import urlparse

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.realtime import build_full_state, ws_manager
from app.services.session import SessionService

router = APIRouter()
logger = logging.getLogger(__name__)

_DEFAULT_ALLOWED_ORIGINS = "http://localhost:8980,http://localhost:8000,http://localhost:5173"


def _allowed_origins() -> set[str]:
    return {
        origin.strip().rstrip("/")
        for origin in os.getenv("ALLOWED_ORIGINS", _DEFAULT_ALLOWED_ORIGINS).split(",")
        if origin.strip()
    }


def _origin_allowed(websocket: WebSocket) -> bool:
    headers = getattr(websocket, "headers", None)
    if not headers:
        return True
    origin = headers.get("origin")
    if not origin:
        return True
    normalized_origin = origin.strip().rstrip("/")
    allowed = _allowed_origins()
    if "*" in allowed or normalized_origin in allowed:
        return True
    host_header = headers.get("host")
    if host_header:
        parsed = urlparse(normalized_origin)
        if parsed.netloc and parsed.netloc.lower() == host_header.strip().lower():
            return True
    return False


def _extract_ws_token(websocket: WebSocket) -> tuple[str | None, str | None]:
    """Extract auth token preferring headers/subprotocol over query string.

    Returns ``(token, accepted_subprotocol)``.
    """
    headers = getattr(websocket, "headers", None) or {}
    auth_header = str(headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
        if candidate:
            return candidate, None

    protocol_header = str(headers.get("sec-websocket-protocol") or "").strip()
    if protocol_header:
        parts = [p.strip() for p in protocol_header.split(",") if p.strip()]
        for part in parts:
            if part.lower().startswith("bearer."):
                candidate = part[7:].strip()
                if candidate:
                    return candidate, part
        if len(parts) >= 2 and parts[0].lower() == "trishul-auth" and parts[1]:
            return parts[1], parts[0]

    query_token = websocket.query_params.get("token")
    return (query_token if query_token else None), None


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    if not _origin_allowed(websocket):
        await websocket.close(code=1008, reason="Origin not allowed")
        return

    token, accepted_subprotocol = _extract_ws_token(websocket)
    session_service = SessionService()
    valid, _username, reason = await asyncio.to_thread(
        session_service.validate_token,
        token,
        touch=True,
    )
    if not valid:
        if hasattr(websocket, "accept"):
            await websocket.accept()
        await websocket.close(code=4001, reason=reason or "Unauthorized")
        return

    if accepted_subprotocol:
        await ws_manager.connect(websocket, token=str(token), subprotocol=accepted_subprotocol)
    else:
        await ws_manager.connect(websocket, token=str(token))

    try:
        await ws_manager.send_to(websocket, await build_full_state())

        while True:
            payload = await websocket.receive_text()
            valid, _username, reason = await asyncio.to_thread(
                session_service.validate_token,
                token,
                touch=True,
            )
            if not valid:
                await websocket.close(code=4001, reason=reason or "Unauthorized")
                ws_manager.disconnect(websocket)
                break
            if payload == "ping":
                send_text_to = getattr(ws_manager, "send_text_to", None)
                if callable(send_text_to):
                    await send_text_to(websocket, "pong")
                else:
                    await websocket.send_text("pong")
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        logger.exception("Unexpected websocket error")
        ws_manager.disconnect(websocket)
