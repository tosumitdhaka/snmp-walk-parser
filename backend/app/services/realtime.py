from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from app.core.config import Settings, get_settings
from app.services.session import SessionService

logger = logging.getLogger(__name__)

WS_SEND_TIMEOUT_SECONDS = 5.0
STATS_BROADCAST_DEBOUNCE_SECONDS = 0.25


@dataclass(slots=True)
class ManagedConnection:
    websocket: WebSocket
    token: str
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class WebSocketManager:
    def __init__(self) -> None:
        self._connections: dict[WebSocket, ManagedConnection] = {}

    async def connect(
        self,
        websocket: WebSocket,
        *,
        token: str,
        subprotocol: str | None = None,
    ) -> None:
        if subprotocol:
            await websocket.accept(subprotocol=subprotocol)
        else:
            await websocket.accept()
        self._connections[websocket] = ManagedConnection(websocket=websocket, token=token)
        logger.debug("WebSocket client connected; active=%d", len(self._connections))

    def disconnect(self, websocket: WebSocket) -> None:
        if self._connections.pop(websocket, None) is not None:
            logger.debug("WebSocket client disconnected; active=%d", len(self._connections))

    async def send_to(self, websocket: WebSocket, payload: dict[str, Any]) -> None:
        try:
            text_payload = json.dumps(payload, default=str)
            await self._send_serialized(websocket, payload, text_payload)
        except Exception:
            self.disconnect(websocket)

    async def send_text_to(self, websocket: WebSocket, text: str) -> None:
        """Send a raw text frame serialized by the connection's send lock."""
        conn = self._connections.get(websocket)
        lock = conn.send_lock if conn is not None else None
        if lock is not None:
            async with lock:
                await asyncio.wait_for(
                    websocket.send_text(text),
                    timeout=WS_SEND_TIMEOUT_SECONDS,
                )
        else:
            await asyncio.wait_for(
                websocket.send_text(text),
                timeout=WS_SEND_TIMEOUT_SECONDS,
            )

    async def _send_serialized(
        self,
        websocket: WebSocket,
        payload: dict[str, Any],
        text_payload: str,
        *,
        lock: asyncio.Lock | None = None,
    ) -> None:
        effective_lock = lock
        if effective_lock is None:
            conn = self._connections.get(websocket)
            effective_lock = conn.send_lock if conn is not None else None

        async def _do_send() -> None:
            if hasattr(websocket, "send_text"):
                await asyncio.wait_for(
                    websocket.send_text(text_payload),
                    timeout=WS_SEND_TIMEOUT_SECONDS,
                )
            else:
                await asyncio.wait_for(
                    websocket.send_json(payload),
                    timeout=WS_SEND_TIMEOUT_SECONDS,
                )

        if effective_lock is not None:
            async with effective_lock:
                await _do_send()
        else:
            await _do_send()

    async def broadcast(
        self,
        payload: dict[str, Any],
        *,
        settings: Settings | None = None,
    ) -> None:
        if not self._connections:
            return

        connections = list(self._connections.values())
        session_service = SessionService(settings or get_settings())
        unique_tokens = {conn.token for conn in connections}

        def _validate_tokens() -> dict[str, bool]:
            validity: dict[str, bool] = {}
            for tok in unique_tokens:
                valid, _username, _reason = session_service.validate_token(tok, touch=False)
                validity[tok] = valid
            return validity

        token_validity = await asyncio.to_thread(_validate_tokens)

        auth_dead: list[ManagedConnection] = []
        live: list[ManagedConnection] = []
        for connection in connections:
            if not token_validity.get(connection.token, False):
                auth_dead.append(connection)
            else:
                live.append(connection)

        transport_dead: list[ManagedConnection] = []
        if live:
            text_payload = json.dumps(payload, default=str)

            async def _send_one(conn: ManagedConnection) -> ManagedConnection | None:
                try:
                    await self._send_serialized(conn.websocket, payload, text_payload)
                    return None
                except Exception:
                    return conn

            results = await asyncio.gather(
                *(_send_one(conn) for conn in live),
                return_exceptions=False,
            )
            transport_dead = [conn for conn in results if conn is not None]

        if auth_dead:
            await asyncio.gather(
                *(
                    self._close_connection(conn, reason="Unauthorized", code=4001)
                    for conn in auth_dead
                ),
                return_exceptions=True,
            )
        if transport_dead:
            await asyncio.gather(
                *(
                    self._close_connection(conn, reason="Send failed", code=1011)
                    for conn in transport_dead
                ),
                return_exceptions=True,
            )

    async def close_sessions_for_token(self, token: str, *, reason: str = "Logged out") -> None:
        targets = [item for item in list(self._connections.values()) if item.token == token]
        if not targets:
            return
        await asyncio.gather(
            *(self._close_connection(connection, reason=reason, code=4001) for connection in targets),
            return_exceptions=True,
        )

    async def shutdown(self) -> None:
        _cancel_pending_stats_broadcast()
        targets = list(self._connections.values())
        if not targets:
            return
        await asyncio.gather(
            *(
                self._close_connection(connection, reason="Server shutting down", code=1001)
                for connection in targets
            ),
            return_exceptions=True,
        )
        self._connections.clear()

    async def _close_connection(
        self,
        connection: ManagedConnection,
        *,
        reason: str,
        code: int = 4001,
    ) -> None:
        try:
            await connection.websocket.close(code=code, reason=reason)
        except Exception:
            pass
        self.disconnect(connection.websocket)


ws_manager = WebSocketManager()


async def broadcast_reauth_required() -> None:
    """Notify every live client that its session was invalidated.

    A credential update wipes every session row, so a regular broadcast (which
    re-validates tokens against the session store) could never reach those
    clients. Send an explicit reauth event and close each connection with the
    4001 code so the UI returns to the login screen immediately instead of
    waiting for the next REST 401.
    """
    connections = list(ws_manager._connections.values())
    if not connections:
        return
    payload: dict[str, Any] = {"type": "reauth_required", "reason": "credentials_updated"}
    text_payload = json.dumps(payload, default=str)

    async def _notify_and_close(connection: ManagedConnection) -> None:
        try:
            await ws_manager._send_serialized(connection.websocket, payload, text_payload)
        except Exception:
            pass
        await ws_manager._close_connection(connection, reason="Session invalidated", code=4001)

    await asyncio.gather(*(_notify_and_close(conn) for conn in connections), return_exceptions=True)


_MIB_SOURCE_EXTENSIONS = {".mib", ".txt", ".my"}


def _count_source_files() -> int:
    """Count uploaded MIB source files without scanning module contents."""
    try:
        from app.core.config import get_settings
        upload_dir = get_settings().data_dir / "mibs"
        if not upload_dir.exists():
            return 0
        return sum(
            1 for p in upload_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in _MIB_SOURCE_EXTENSIONS
        )
    except Exception:
        return 0


def _mib_summary_from_bundle() -> dict[str, int]:
    from app.services.bundle_state import get_bundle
    bundle = get_bundle()
    source_files = _count_source_files()
    if bundle is None:
        return {"loaded": 0, "failed": 0, "total": 0, "traps_available": 0, "source_files": source_files}
    module_count = len(bundle.modules)
    traps_total = sum(len(mod.notifications) for mod in bundle.modules.values())
    return {
        "loaded": module_count,
        "failed": 0,
        "total": module_count,
        "traps_available": traps_total,
        "source_files": source_files,
    }


async def build_full_state(settings: Settings | None = None) -> dict[str, Any]:
    from app.services import simulator_service, traps_service, stats_service
    from app.services.history import EventHistoryService
    from app.services.runtime import get_runtime_service
    from app.services.state_store import get_state_store
    runtime_settings = settings or get_settings()
    state = get_state_store()
    rt = get_runtime_service()
    return {
        "type": "full_state",
        "simulator": await simulator_service.get_status(state=state, runtime_service=rt),
        "traps": await traps_service.get_status(state=state, runtime_service=rt),
        "stats": await stats_service.get_stats(
            state=state,
            history_service=EventHistoryService(runtime_settings),
            runtime_service=rt,
        ),
        "mibs": _mib_summary_from_bundle(),
    }


async def broadcast_full_state(settings: Settings | None = None) -> None:
    runtime_settings = settings or get_settings()
    await ws_manager.broadcast(await build_full_state(runtime_settings), settings=runtime_settings)


async def broadcast_status(settings: Settings | None = None) -> None:
    from app.services import simulator_service, traps_service
    from app.services.runtime import get_runtime_service
    from app.services.state_store import get_state_store
    runtime_settings = settings or get_settings()
    state = get_state_store()
    rt = get_runtime_service()
    await ws_manager.broadcast(
        {
            "type": "status",
            "simulator": await simulator_service.get_status(state=state, runtime_service=rt),
            "traps": await traps_service.get_status(state=state, runtime_service=rt),
        },
        settings=runtime_settings,
    )


async def broadcast_stats(settings: Settings | None = None) -> None:
    from app.services import stats_service
    from app.services.history import EventHistoryService
    from app.services.runtime import get_runtime_service
    from app.services.state_store import get_state_store
    runtime_settings = settings or get_settings()
    await ws_manager.broadcast(
        {
            "type": "stats",
            "stats": await stats_service.get_stats(
                state=get_state_store(),
                history_service=EventHistoryService(runtime_settings),
                runtime_service=get_runtime_service(),
            ),
        },
        settings=runtime_settings,
    )


async def broadcast_mibs(settings: Settings | None = None) -> None:
    runtime_settings = settings or get_settings()
    await ws_manager.broadcast(
        {
            "type": "mibs",
            "mibs": _mib_summary_from_bundle(),
        },
        settings=runtime_settings,
    )


async def broadcast_trap_event(
    trap: dict[str, Any],
    *,
    settings: Settings | None = None,
) -> None:
    runtime_settings = settings or get_settings()
    await ws_manager.broadcast(
        {
            "type": "trap",
            "trap": trap,
        },
        settings=runtime_settings,
    )


async def broadcast_simulator_log(
    entry: dict[str, Any],
    *,
    settings: Settings | None = None,
) -> None:
    runtime_settings = settings or get_settings()
    await ws_manager.broadcast(
        {
            "type": "simulator_log",
            "entry": entry,
        },
        settings=runtime_settings,
    )


def _schedule(coro: Any, *, label: str) -> asyncio.Task[Any] | None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        try:
            coro.close()
        except Exception:
            pass
        return None

    task = loop.create_task(coro)

    def _log_failure(done_task: asyncio.Task[Any]) -> None:
        if done_task.cancelled():
            return
        try:
            done_task.result()
        except Exception:
            logger.exception("Realtime %s task failed", label)

    task.add_done_callback(_log_failure)
    return task


_pending_stats_task: asyncio.Task[Any] | None = None
_pending_stats_settings: Settings | None = None


def _cancel_pending_stats_broadcast() -> None:
    global _pending_stats_task, _pending_stats_settings
    if _pending_stats_task is not None and not _pending_stats_task.done():
        _pending_stats_task.cancel()
    _pending_stats_task = None
    _pending_stats_settings = None


def schedule_stats_broadcast(settings: Settings | None = None) -> None:
    global _pending_stats_task, _pending_stats_settings
    _pending_stats_settings = settings
    if _pending_stats_task is not None and not _pending_stats_task.done():
        return

    async def _debounced_stats() -> None:
        global _pending_stats_task, _pending_stats_settings
        try:
            await asyncio.sleep(STATS_BROADCAST_DEBOUNCE_SECONDS)
            target_settings = _pending_stats_settings
            _pending_stats_task = None
            _pending_stats_settings = None
            await broadcast_stats(settings=target_settings)
        except asyncio.CancelledError:
            _pending_stats_task = None
            _pending_stats_settings = None
            raise

    _pending_stats_task = _schedule(_debounced_stats(), label="stats")


def schedule_simulator_log_broadcast(
    entry: dict[str, Any],
    *,
    settings: Settings | None = None,
) -> None:
    _schedule(broadcast_simulator_log(entry, settings=settings), label="simulator_log")
